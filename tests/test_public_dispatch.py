import os
import subprocess
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

from worker.public_dispatch import (
    PUBLIC_WORKER_ID, _worker_snapshot, dispatch_next_public,
)
from worker.protocol import PROTOCOL_VERSION
from worker.queue_store import empty_state, enqueue


NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
STAMP = NOW.isoformat()


def make_task():
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "idempotency_key": "dispatch-" + str(uuid4()),
        "task_type": "system.echo",
        "data_classification": "public",
        "required_capabilities": ["basic_processing"],
        "resource_request": {
            "cpu_cores": 1, "memory_mb": 256, "max_output_bytes": 4096
        },
        "timeout_seconds": 60,
        "created_at": STAMP,
        "lease_expires_at": "2026-11-28T12:05:00+00:00",
        "payload": {"message": "dispatch smoke test"},
    }


class PublicDispatchTests(unittest.TestCase):
    def test_worker_snapshot_counts_existing_public_leases(self):
        state = empty_state()
        state["items"] = [
            {"status": "leased", "lease": {"worker_id": PUBLIC_WORKER_ID}},
            {"status": "leased", "lease": {"worker_id": "other"}},
        ]
        snapshot = _worker_snapshot(state, NOW)
        self.assertEqual(snapshot["active_leases"], 1)
        self.assertEqual(snapshot["registration"]["worker_kind"], "public_actions")

    @patch.dict(os.environ, {"GH_TOKEN": "test-token"})
    @patch("worker.public_dispatch.GitQueueStore")
    def test_no_eligible_task_does_not_dispatch(self, store_type):
        store_type.return_value.load.return_value = empty_state()
        with patch("worker.public_dispatch.subprocess.run") as run:
            result = dispatch_next_public("Dinos17/OSSIN-Public-Compute", now=NOW)
        self.assertFalse(result["dispatched"])
        run.assert_not_called()
        store_type.return_value.save.assert_not_called()

    @patch.dict(os.environ, {"GH_TOKEN": "test-token"})
    @patch("worker.public_dispatch.GitQueueStore")
    def test_lease_is_persisted_before_workflow_dispatch(self, store_type):
        state, _ = enqueue(empty_state(), make_task(), now=NOW)
        store = store_type.return_value
        store.load.return_value = state
        store.save.return_value = "queue-commit-sha"
        events = []

        def save_side_effect(updated, message):
            events.append(("persist", updated["items"][0]["status"]))
            return "queue-commit-sha"

        def run_side_effect(command, **kwargs):
            events.append(("dispatch", command))
            return subprocess.CompletedProcess(command, 0, "", "")

        store.save.side_effect = save_side_effect
        with patch("worker.public_dispatch.subprocess.run", side_effect=run_side_effect):
            result = dispatch_next_public("Dinos17/OSSIN-Public-Compute", now=NOW)

        self.assertTrue(result["dispatched"])
        self.assertEqual(events[0], ("persist", "leased"))
        self.assertEqual(events[1][0], "dispatch")
        self.assertIn("inputs[work_id]=" + result["work_id"], events[1][1])
        self.assertEqual(result["queue_commit"], "queue-commit-sha")

    @patch.dict(os.environ, {"GH_TOKEN": "test-token"})
    @patch("worker.public_dispatch.GitQueueStore")
    def test_dispatch_failure_keeps_persisted_lease(self, store_type):
        state, _ = enqueue(empty_state(), make_task(), now=NOW)
        store = store_type.return_value
        store.load.return_value = state
        store.save.return_value = "queue-commit-sha"
        with patch(
            "worker.public_dispatch.subprocess.run",
            return_value=subprocess.CompletedProcess(["gh"], 1, "", "API error"),
        ):
            with self.assertRaisesRegex(RuntimeError, "lease will expire safely"):
                dispatch_next_public("Dinos17/OSSIN-Public-Compute", now=NOW)
        store.save.assert_called_once()


if __name__ == "__main__":
    unittest.main()
