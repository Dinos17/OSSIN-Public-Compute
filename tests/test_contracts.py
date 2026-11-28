import unittest
from uuid import uuid4

from worker.contracts import validate_public_task
from worker.protocol import PROTOCOL_VERSION, ProtocolError

NOW = "2026-11-28T12:00:00+00:00"
EXPIRY = "2026-11-28T12:05:00+00:00"


def task(task_type="system.echo", payload=None, capabilities=None):
    if payload is None:
        payload = {"message": "safe public test"} if task_type == "system.echo" else (
            {"query": "public records", "limit": 5} if task_type == "public_web.search"
            else {"urls": ["https://en.wikipedia.org/wiki/OSINT"]}
        )
    if capabilities is None:
        capabilities = ["basic_processing"] if task_type == "system.echo" else ["http_fetch"]
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "idempotency_key": "test-" + str(uuid4()),
        "task_type": task_type,
        "data_classification": "public",
        "required_capabilities": capabilities,
        "resource_request": {"cpu_cores": 1, "memory_mb": 256, "max_output_bytes": 4096},
        "timeout_seconds": 60,
        "created_at": NOW,
        "lease_expires_at": EXPIRY,
        "payload": payload,
    }


class PublicTaskContractTests(unittest.TestCase):
    def assert_rejected(self, value, **kwargs):
        with self.assertRaises(ProtocolError):
            validate_public_task(value, **kwargs)

    def test_accepts_valid_public_echo_task(self):
        value = task()
        self.assertEqual(validate_public_task(value, value["work_id"]), value)

    def test_accepts_bounded_public_search(self):
        value = task("public_web.search")
        self.assertEqual(validate_public_task(value), value)

    def test_accepts_bounded_public_fetch(self):
        value = task("public_web.fetch")
        self.assertEqual(validate_public_task(value), value)

    def test_rejects_mismatched_work_uuid(self):
        self.assert_rejected(task(), expected_work_id=str(uuid4()))

    def test_rejects_private_task(self):
        value = task()
        value["data_classification"] = "private"
        self.assert_rejected(value)

    def test_rejects_unsupported_task_type(self):
        self.assert_rejected(task("system.shell", {}))

    def test_rejects_unapproved_payload_fields(self):
        self.assert_rejected(task(payload={"message": "safe", "private_evidence": "no"}))

    def test_rejects_message_over_limit(self):
        self.assert_rejected(task(payload={"message": "x" * 2001}))

    def test_rejects_capability_mismatch(self):
        self.assert_rejected(task(capabilities=["http_fetch"]))

    def test_rejects_invalid_search_and_fetch_payloads(self):
        self.assert_rejected(task("public_web.search", {"query": " ", "limit": 5}))
        self.assert_rejected(task("public_web.search", {"query": "x", "limit": 11}))
        self.assert_rejected(task("public_web.fetch", {"urls": ["https://example.com/"]}))
        self.assert_rejected(task("public_web.fetch", {"urls": ["https://en.wikipedia.org/"] * 4}))


if __name__ == "__main__":
    unittest.main()
