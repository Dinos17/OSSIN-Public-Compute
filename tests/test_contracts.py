import unittest
from datetime import datetime, timezone
from uuid import uuid4

from worker.contracts import (
    CONTRACT_VERSION,
    ContractError,
    make_result,
    validate_task,
)


class PublicTaskContractTests(unittest.TestCase):
    def setUp(self):
        self.task_id = str(uuid4())
        self.task = {
            "task_id": self.task_id,
            "contract_version": CONTRACT_VERSION,
            "agent_id": "ossin-test",
            "task_type": "system.echo",
            "execution_target": "public_compute",
            "required_capabilities": ["basic_processing"],
            "payload": {"message": "safe public test"},
            "created_at": "2026-11-28T12:00:00+00:00",
            "timeout_seconds": 60,
        }

    def assert_rejected(self, task):
        with self.assertRaises(ContractError):
            validate_task(task, self.task_id)

    def test_accepts_valid_public_echo_task(self):
        self.assertEqual(validate_task(self.task, self.task_id), self.task)

    def test_rejects_mismatched_task_uuid(self):
        task = {**self.task, "task_id": str(uuid4())}
        self.assert_rejected(task)

    def test_rejects_invalid_task_uuid(self):
        task = {**self.task, "task_id": "not-a-uuid"}
        self.assert_rejected(task)

    def test_rejects_wrong_execution_target(self):
        task = {**self.task, "execution_target": "private"}
        self.assert_rejected(task)

    def test_rejects_unsupported_task_type(self):
        task = {**self.task, "task_type": "public_web.search"}
        self.assert_rejected(task)

    def test_rejects_private_or_unapproved_payload_fields(self):
        task = {**self.task, "payload": {
            "message": "safe",
            "private_evidence": "must not be accepted",
        }}
        self.assert_rejected(task)

    def test_rejects_extra_top_level_fields(self):
        task = {**self.task, "callback_token": "secret"}
        self.assert_rejected(task)

    def test_rejects_message_over_limit(self):
        task = {**self.task, "payload": {"message": "x" * 2001}}
        self.assert_rejected(task)

    def test_rejects_unsupported_capability(self):
        task = {**self.task, "required_capabilities": ["http_fetch"]}
        self.assert_rejected(task)

    def test_rejects_non_list_capabilities(self):
        task = {**self.task, "required_capabilities": "basic_processing"}
        self.assert_rejected(task)

    def test_rejects_timeout_outside_bounds(self):
        for timeout in (0, 301, True):
            with self.subTest(timeout=timeout):
                self.assert_rejected({**self.task, "timeout_seconds": timeout})

    def test_rejects_invalid_timestamp(self):
        task = {**self.task, "created_at": "not-a-timestamp"}
        self.assert_rejected(task)

    def test_rejects_wrong_contract_version(self):
        task = {**self.task, "contract_version": "1.0"}
        self.assert_rejected(task)

    def test_result_contains_correlation_and_public_environment(self):
        result = make_result(
            task_id=self.task_id,
            status="succeeded",
            worker_id="public-test-worker",
            started_at=datetime.now(timezone.utc),
            output={"message": "safe public test"},
        )
        self.assertEqual(result["task_id"], self.task_id)
        self.assertEqual(result["contract_version"], CONTRACT_VERSION)
        self.assertEqual(result["execution_environment"], "public_compute")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["provenance"], [])


if __name__ == "__main__":
    unittest.main()
