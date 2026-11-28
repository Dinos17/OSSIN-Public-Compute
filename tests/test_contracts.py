import unittest
from datetime import datetime, timezone
from uuid import uuid4

from worker.contracts import CONTRACT_VERSION, ContractError, make_result, validate_task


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

    def test_accepts_bounded_public_search(self):
        task = {**self.task, "agent_id": "web_intelligence", "task_type": "public_web.search",
                "required_capabilities": ["http_fetch"],
                "payload": {"query": "public records", "limit": 5}}
        self.assertEqual(validate_task(task, self.task_id), task)

    def test_accepts_bounded_public_fetch(self):
        task = {**self.task, "agent_id": "web_intelligence", "task_type": "public_web.fetch",
                "required_capabilities": ["http_fetch"],
                "payload": {"urls": ["https://en.wikipedia.org/wiki/OSINT"]}}
        self.assertEqual(validate_task(task, self.task_id), task)

    def test_rejects_mismatched_task_uuid(self):
        self.assert_rejected({**self.task, "task_id": str(uuid4())})

    def test_rejects_invalid_task_uuid(self):
        self.assert_rejected({**self.task, "task_id": "not-a-uuid"})

    def test_rejects_wrong_execution_target(self):
        self.assert_rejected({**self.task, "execution_target": "private"})

    def test_rejects_unsupported_task_type(self):
        self.assert_rejected({**self.task, "task_type": "system.shell"})

    def test_rejects_private_or_unapproved_payload_fields(self):
        self.assert_rejected({**self.task, "payload": {
            "message": "safe", "private_evidence": "must not be accepted"}})

    def test_rejects_extra_top_level_fields(self):
        self.assert_rejected({**self.task, "callback_token": "secret"})

    def test_rejects_message_over_limit(self):
        self.assert_rejected({**self.task, "payload": {"message": "x" * 2001}})

    def test_rejects_unsupported_capability(self):
        self.assert_rejected({**self.task, "required_capabilities": ["shell"]})

    def test_rejects_capability_mismatch(self):
        self.assert_rejected({**self.task, "required_capabilities": ["http_fetch"]})

    def test_rejects_non_list_capabilities(self):
        self.assert_rejected({**self.task, "required_capabilities": "basic_processing"})

    def test_rejects_invalid_search_and_fetch_payloads(self):
        invalid = [
            {**self.task, "task_type": "public_web.search", "required_capabilities": ["http_fetch"],
             "payload": {"query": " ", "limit": 5}},
            {**self.task, "task_type": "public_web.search", "required_capabilities": ["http_fetch"],
             "payload": {"query": "x", "limit": 11}},
            {**self.task, "task_type": "public_web.fetch", "required_capabilities": ["http_fetch"],
             "payload": {"urls": ["https://example.com/"]}},
            {**self.task, "task_type": "public_web.fetch", "required_capabilities": ["http_fetch"],
             "payload": {"urls": ["https://en.wikipedia.org/"] * 4}},
        ]
        for task in invalid:
            with self.subTest(task=task):
                self.assert_rejected(task)

    def test_rejects_timeout_outside_bounds(self):
        for timeout in (0, 301, True):
            with self.subTest(timeout=timeout):
                self.assert_rejected({**self.task, "timeout_seconds": timeout})

    def test_rejects_invalid_timestamp(self):
        self.assert_rejected({**self.task, "created_at": "not-a-timestamp"})

    def test_rejects_wrong_contract_version(self):
        self.assert_rejected({**self.task, "contract_version": "1.0"})

    def test_result_contains_correlation_and_public_environment(self):
        result = make_result(
            task_id=self.task_id, status="succeeded", worker_id="public-test-worker",
            started_at=datetime.now(timezone.utc), output={"message": "safe public test"})
        self.assertEqual(result["task_id"], self.task_id)
        self.assertEqual(result["contract_version"], CONTRACT_VERSION)
        self.assertEqual(result["execution_environment"], "public_compute")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["provenance"], [])


if __name__ == "__main__":
    unittest.main()
