import unittest
from uuid import uuid4

from worker.protocol import (
    PROTOCOL_VERSION, ProtocolError, validate_lease,
    validate_result_envelope, validate_task_envelope,
    validate_worker_registration,
)

NOW = "2026-11-28T12:00:00+00:00"
LATER = "2026-11-28T12:05:00+00:00"

def task():
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "idempotency_key": "public-job-001",
        "task_type": "system.echo",
        "data_classification": "public",
        "required_capabilities": ["basic_processing"],
        "resource_request": {"cpu_cores": 1, "memory_mb": 256, "max_output_bytes": 4096},
        "timeout_seconds": 60,
        "created_at": NOW,
        "lease_expires_at": LATER,
        "payload": {"message": "safe public work"},
    }

def registration():
    return {
        "protocol_version": PROTOCOL_VERSION,
        "worker_id": "ossin-public-actions-01",
        "worker_kind": "public_actions",
        "capabilities": ["basic_processing", "http_fetch"],
        "capacity": {"cpu_cores": 2, "memory_mb": 4096},
        "registered_at": NOW,
    }

def lease():
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "worker_id": "ossin-public-actions-01",
        "lease_id": str(uuid4()),
        "issued_at": NOW,
        "expires_at": LATER,
    }

def result():
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "worker_id": "ossin-public-actions-01",
        "status": "succeeded",
        "started_at": NOW,
        "completed_at": LATER,
        "output": {"answer": "ok"},
        "provenance": [],
        "error_summary": None,
    }

class SharedProtocolTests(unittest.TestCase):
    def assert_rejected(self, validator, value, **kwargs):
        with self.assertRaises(ProtocolError):
            validator(value, **kwargs)

    def test_accepts_valid_public_task(self):
        value = task()
        self.assertEqual(validate_task_envelope(value, public_worker=True), value)

    def test_public_worker_rejects_private_task(self):
        value = task()
        value["data_classification"] = "private"
        self.assert_rejected(validate_task_envelope, value, public_worker=True)

    def test_private_task_is_valid_for_private_gateway(self):
        value = task()
        value["data_classification"] = "private"
        self.assertEqual(validate_task_envelope(value), value)

    def test_rejects_unknown_task_fields(self):
        value = task()
        value["session_token"] = "never-allowed"
        self.assert_rejected(validate_task_envelope, value)

    def test_rejects_wrong_protocol_version(self):
        value = task()
        value["protocol_version"] = "1.1"
        self.assert_rejected(validate_task_envelope, value)

    def test_rejects_unbounded_resources_and_boolean_integers(self):
        for bad in (0, 65, True):
            value = task()
            value["resource_request"]["cpu_cores"] = bad
            self.assert_rejected(validate_task_envelope, value)

    def test_rejects_naive_timestamps(self):
        value = task()
        value["created_at"] = "2026-11-28T12:00:00"
        self.assert_rejected(validate_task_envelope, value)

    def test_rejects_expired_or_excessive_task_lease(self):
        value = task()
        value["lease_expires_at"] = NOW
        self.assert_rejected(validate_task_envelope, value)
        value = task()
        value["lease_expires_at"] = "2026-11-28T13:00:00+00:00"
        self.assert_rejected(validate_task_envelope, value)

    def test_accepts_worker_registration(self):
        value = registration()
        self.assertEqual(validate_worker_registration(value), value)

    def test_rejects_unknown_worker_kind(self):
        value = registration()
        value["worker_kind"] = "untrusted_runner"
        self.assert_rejected(validate_worker_registration, value)

    def test_rejects_unknown_worker_capability(self):
        value = registration()
        value["capabilities"].append("shell")
        self.assert_rejected(validate_worker_registration, value)

    def test_accepts_lease(self):
        value = lease()
        self.assertEqual(validate_lease(value), value)

    def test_rejects_lease_with_invalid_duration(self):
        value = lease()
        value["expires_at"] = "2026-11-28T12:00:00+00:00"
        self.assert_rejected(validate_lease, value)

    def test_accepts_correlated_result_envelope(self):
        value = result()
        self.assertEqual(validate_result_envelope(value), value)

    def test_rejects_result_completed_before_start(self):
        value = result()
        value["completed_at"] = "2026-11-28T11:59:00+00:00"
        self.assert_rejected(validate_result_envelope, value)

    def test_rejects_result_with_unknown_fields(self):
        value = result()
        value["private_payload"] = "not allowed"
        self.assert_rejected(validate_result_envelope, value)

if __name__ == "__main__":
    unittest.main()
