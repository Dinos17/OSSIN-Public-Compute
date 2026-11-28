import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

from worker.private_claim import build_worker_snapshot, claim_private_task
from worker.protocol import PROTOCOL_VERSION, ProtocolError
from worker.queue_store import empty_state, enqueue

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
STAMP = NOW.isoformat()


def registration(kind="private_actions"):
    return {
        "protocol_version": PROTOCOL_VERSION,
        "worker_id": "ossin-private-actions",
        "worker_kind": kind,
        "capabilities": ["basic_processing", "http_fetch"],
        "capacity": {"cpu_cores": 2, "memory_mb": 4096},
        "registered_at": STAMP,
    }


def private_task():
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "idempotency_key": "private-" + str(uuid4()),
        "task_type": "system.echo",
        "data_classification": "private",
        "required_capabilities": ["basic_processing"],
        "resource_request": {"cpu_cores": 1, "memory_mb": 256, "max_output_bytes": 4096},
        "timeout_seconds": 60,
        "created_at": STAMP,
        "lease_expires_at": "2026-11-28T12:05:00+00:00",
        "payload": {},
    }


class PrivateClaimTests(unittest.TestCase):
    def test_snapshot_rejects_public_worker_kind(self):
        with self.assertRaisesRegex(ProtocolError, "private_actions or thinkpad"):
            build_worker_snapshot(registration("public_actions"), empty_state(), now=NOW)

    def test_claim_leases_private_task_and_persists_before_return(self):
        state, _ = enqueue(empty_state(), private_task(), now=NOW)
        store = patch("worker.private_claim.GitQueueStore").start()
        self.addCleanup(patch.stopall)
        store.return_value.load.return_value = state
        store.return_value.save.return_value = "commit-sha"
        result = claim_private_task(".", registration(), now=NOW)
        self.assertTrue(result["claimed"])
        self.assertEqual(result["task"]["data_classification"], "private")
        self.assertEqual(result["task"]["payload"], {})
        self.assertEqual(result["lease"]["worker_id"], "ossin-private-actions")
        store.return_value.save.assert_called_once()
        persisted = store.return_value.save.call_args.args[0]
        self.assertEqual(persisted["items"][0]["status"], "leased")

    def test_specific_work_id_claim_does_not_claim_another_task(self):
        first, _ = enqueue(empty_state(), private_task(), now=NOW)
        other = private_task()
        full, _ = enqueue(first, other, now=NOW)
        store = patch("worker.private_claim.GitQueueStore").start()
        self.addCleanup(patch.stopall)
        store.return_value.load.return_value = full
        store.return_value.save.return_value = "commit-sha"
        result = claim_private_task(".", registration(), work_id=other["work_id"], now=NOW)
        self.assertTrue(result["claimed"])
        self.assertEqual(result["task"]["work_id"], other["work_id"])
        persisted = store.return_value.save.call_args.args[0]
        self.assertEqual(len(persisted["items"]), 2)
        statuses = {item["task"]["work_id"]: item["status"] for item in persisted["items"]}
        self.assertEqual(statuses[other["work_id"]], "leased")
        self.assertEqual(statuses[first["items"][0]["task"]["work_id"]], "queued")

    def test_specific_claim_rejects_public_task(self):
        public = dict(private_task())
        public["data_classification"] = "public"
        public["payload"] = {"message": "safe"}
        state, _ = enqueue(empty_state(), public, now=NOW)
        store = patch("worker.private_claim.GitQueueStore").start()
        self.addCleanup(patch.stopall)
        store.return_value.load.return_value = state
        with self.assertRaisesRegex(ProtocolError, "private-classified"):
            claim_private_task(".", registration(), work_id=public["work_id"], now=NOW)

    def test_no_private_task_returns_without_persisting(self):
        store = patch("worker.private_claim.GitQueueStore").start()
        self.addCleanup(patch.stopall)
        store.return_value.load.return_value = empty_state()
        result = claim_private_task(".", registration(), now=NOW)
        self.assertFalse(result["claimed"])
        store.return_value.save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
