import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from worker.protocol import PROTOCOL_VERSION, ProtocolError
from worker.queue_store import (
    claim_next, complete, empty_state, enqueue, expire_leases,
    load_state, save_state, validate_state,
)

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
STAMP = NOW.isoformat()


def task(classification="public"):
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "idempotency_key": "idempotency-" + str(uuid4()),
        "task_type": "system.echo",
        "data_classification": classification,
        "required_capabilities": ["basic_processing"],
        "resource_request": {"cpu_cores": 1, "memory_mb": 256, "max_output_bytes": 4096},
        "timeout_seconds": 60,
        "created_at": STAMP,
        "lease_expires_at": "2026-11-28T12:05:00+00:00",
        "payload": {} if classification == "private" else {"message": "public-safe"},
    }


def worker(kind="public_actions", worker_id="public-worker"):
    return {
        "registration": {
            "protocol_version": PROTOCOL_VERSION,
            "worker_id": worker_id,
            "worker_kind": kind,
            "capabilities": ["basic_processing"],
            "capacity": {"cpu_cores": 2, "memory_mb": 2048},
            "registered_at": STAMP,
        },
        "available": True,
        "active_leases": 0,
        "last_heartbeat_at": STAMP,
        "available_resources": {"cpu_cores": 2, "memory_mb": 2048},
    }


def result(assignment, private=False):
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": assignment["task"]["work_id"],
        "attempt_id": assignment["task"]["attempt_id"],
        "worker_id": assignment["lease"]["worker_id"],
        "status": "succeeded",
        "started_at": STAMP,
        "completed_at": "2026-11-28T12:00:30+00:00",
        "output": {} if private else {"ok": True},
        "provenance": [],
        "error_summary": None,
    }


class QueueStoreTests(unittest.TestCase):
    def test_enqueue_and_idempotent_repeat(self):
        value = task()
        state, added = enqueue(empty_state(), value, now=NOW)
        self.assertTrue(added)
        same, added_again = enqueue(state, value, now=NOW)
        self.assertFalse(added_again)
        self.assertEqual(same, state)

    def test_rejects_private_payload_in_public_queue(self):
        value = task("private")
        value["payload"] = {"private_message": "must not enter public repo"}
        with self.assertRaises(ProtocolError):
            enqueue(empty_state(), value, now=NOW)

    def test_private_opaque_task_can_be_queued(self):
        state, added = enqueue(empty_state(), task("private"), now=NOW)
        self.assertTrue(added)
        self.assertEqual(state["items"][0]["task"]["payload"], {})

    def test_public_queue_rejects_task_types_not_enabled_on_public_worker(self):
        value = task()
        value["task_type"] = "arbitrary.execute"
        with self.assertRaises(ProtocolError):
            enqueue(empty_state(), value, now=NOW)

    def test_idempotency_collision_is_rejected(self):
        value = task()
        state, _ = enqueue(empty_state(), value, now=NOW)
        changed = dict(value)
        changed["payload"] = {"message": "different"}
        with self.assertRaises(ProtocolError):
            enqueue(state, changed, now=NOW)

    def test_claim_creates_new_attempt_and_lease(self):
        state, _ = enqueue(empty_state(), task(), now=NOW)
        updated, assignment = claim_next(state, [worker()], now=NOW)
        self.assertIsNotNone(assignment)
        self.assertEqual(updated["items"][0]["status"], "leased")
        self.assertNotEqual(assignment["task"]["attempt_id"], state["items"][0]["task"]["attempt_id"])

    def test_private_task_cannot_be_claimed_by_public_worker(self):
        state, _ = enqueue(empty_state(), task("private"), now=NOW)
        updated, assignment = claim_next(state, [worker()], now=NOW)
        self.assertIsNone(assignment)
        self.assertEqual(updated["items"][0]["status"], "queued")

    def test_expired_lease_is_requeued(self):
        state, _ = enqueue(empty_state(), task(), now=NOW)
        state, _ = claim_next(state, [worker()], now=NOW, lease_seconds=30)
        expired = expire_leases(state, now=datetime(2026, 11, 28, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(expired["items"][0]["status"], "queued")
        self.assertIsNone(expired["items"][0]["lease"])

    def test_completion_requires_matching_worker_and_attempt(self):
        state, _ = enqueue(empty_state(), task(), now=NOW)
        state, assignment = claim_next(state, [worker()], now=NOW)
        bad = result(assignment)
        bad["worker_id"] = "attacker"
        with self.assertRaises(ProtocolError):
            complete(state, bad, now=NOW)

    def test_completion_marks_task_terminal(self):
        state, _ = enqueue(empty_state(), task(), now=NOW)
        state, assignment = claim_next(state, [worker()], now=NOW)
        state = complete(state, result(assignment), now=NOW)
        self.assertEqual(state["items"][0]["status"], "succeeded")
        self.assertIsNone(state["items"][0]["lease"])

    def test_identical_terminal_result_is_idempotent(self):
        state, _ = enqueue(empty_state(), task(), now=NOW)
        state, assignment = claim_next(state, [worker()], now=NOW)
        completed = complete(state, result(assignment), now=NOW)
        self.assertEqual(complete(completed, result(assignment), now=NOW), completed)

    def test_different_result_cannot_overwrite_terminal_task(self):
        state, _ = enqueue(empty_state(), task(), now=NOW)
        state, assignment = claim_next(state, [worker()], now=NOW)
        completed = complete(state, result(assignment), now=NOW)
        changed = result(assignment)
        changed["output"] = {"ok": False}
        with self.assertRaises(ProtocolError):
            complete(completed, changed, now=NOW)

    def test_private_result_cannot_leak_output_or_provenance(self):
        state, _ = enqueue(empty_state(), task("private"), now=NOW)
        state, assignment = claim_next(state, [worker("private_actions", "private-worker")], now=NOW)
        safe = result(assignment, private=True)
        completed = complete(state, safe, now=NOW)
        self.assertEqual(completed["items"][0]["status"], "succeeded")
        unsafe = dict(safe)
        unsafe["output"] = {"private_evidence": "must stay private"}
        with self.assertRaises(ProtocolError):
            complete(state, unsafe, now=NOW)

    def test_save_and_load_round_trip(self):
        state, _ = enqueue(empty_state(), task(), now=NOW)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queue.json"
            save_state(path, state)
            self.assertEqual(load_state(path), state)

    def test_missing_snapshot_starts_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(load_state(Path(directory) / "missing.json"), empty_state())

    def test_rejects_corrupt_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queue.json"
            path.write_text("{bad", encoding="utf-8")
            with self.assertRaises(ProtocolError):
                load_state(path)


if __name__ == "__main__":
    unittest.main()
