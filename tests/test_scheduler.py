import unittest
from datetime import datetime, timezone
from uuid import uuid4

from worker.protocol import PROTOCOL_VERSION, ProtocolError
from worker.scheduler import select_worker

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
STAMP = NOW.isoformat()


def task(classification="public", capabilities=None, cpu=1, memory=256):
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "idempotency_key": "test-key",
        "task_type": "system.echo",
        "data_classification": classification,
        "required_capabilities": capabilities or ["basic_processing"],
        "resource_request": {
            "cpu_cores": cpu, "memory_mb": memory, "max_output_bytes": 4096
        },
        "timeout_seconds": 60,
        "created_at": STAMP,
        "lease_expires_at": "2026-11-28T12:05:00+00:00",
        "payload": {"message": "test"},
    }


def worker(kind, worker_id, *, cpu=4, memory=4096, free_cpu=None,
           free_memory=None, capabilities=None, active=0, heartbeat=STAMP,
           available=True):
    return {
        "registration": {
            "protocol_version": PROTOCOL_VERSION,
            "worker_id": worker_id,
            "worker_kind": kind,
            "capabilities": capabilities or ["basic_processing", "http_fetch"],
            "capacity": {"cpu_cores": cpu, "memory_mb": memory},
            "registered_at": STAMP,
        },
        "available": available,
        "active_leases": active,
        "last_heartbeat_at": heartbeat,
        "available_resources": {
            "cpu_cores": cpu if free_cpu is None else free_cpu,
            "memory_mb": memory if free_memory is None else free_memory,
        },
    }


class SchedulerTests(unittest.TestCase):
    def test_prefers_public_worker_when_load_is_equal(self):
        chosen = select_worker(task(), [
            worker("thinkpad", "laptop"),
            worker("public_actions", "public"),
            worker("private_actions", "private"),
        ], now=NOW)
        self.assertEqual(chosen["worker_id"], "public")

    def test_balances_to_less_loaded_private_worker(self):
        chosen = select_worker(task(), [
            worker("public_actions", "public", free_cpu=1, free_memory=256),
            worker("private_actions", "private", free_cpu=4, free_memory=4096),
        ], now=NOW)
        self.assertEqual(chosen["worker_id"], "private")

    def test_private_task_never_selects_public_worker(self):
        chosen = select_worker(task("private"), [
            worker("public_actions", "public"),
            worker("private_actions", "private"),
        ], now=NOW)
        self.assertEqual(chosen["worker_id"], "private")

    def test_returns_none_when_only_public_worker_for_private_task(self):
        self.assertIsNone(select_worker(
            task("private"), [worker("public_actions", "public")], now=NOW
        ))

    def test_rejects_stale_heartbeat(self):
        stale = "2026-11-28T11:55:00+00:00"
        self.assertIsNone(select_worker(
            task(), [worker("public_actions", "public", heartbeat=stale)], now=NOW
        ))

    def test_rejects_unavailable_or_saturated_worker(self):
        self.assertIsNone(select_worker(
            task(), [worker("public_actions", "public", available=False)], now=NOW
        ))
        self.assertIsNone(select_worker(
            task(), [worker("public_actions", "public", active=8)], now=NOW
        ))

    def test_rejects_insufficient_resources(self):
        self.assertIsNone(select_worker(
            task(cpu=2, memory=1024),
            [worker("public_actions", "public", free_cpu=1, free_memory=512)],
            now=NOW,
        ))

    def test_rejects_missing_capability(self):
        self.assertIsNone(select_worker(
            task(capabilities=["http_fetch"]),
            [worker("public_actions", "public", capabilities=["basic_processing"])],
            now=NOW,
        ))

    def test_lease_correlates_task_and_has_bounded_expiry(self):
        request = task()
        lease = select_worker(request, [worker("public_actions", "public")],
                              now=NOW, lease_seconds=90)
        self.assertEqual(lease["work_id"], request["work_id"])
        self.assertEqual(lease["attempt_id"], request["attempt_id"])
        self.assertEqual(lease["worker_id"], "public")
        self.assertEqual((datetime.fromisoformat(lease["expires_at"]) - NOW).total_seconds(), 90)

    def test_rejects_naive_scheduler_clock(self):
        with self.assertRaises(ProtocolError):
            select_worker(task(), [worker("public_actions", "public")],
                          now=datetime(2026, 11, 28, 12, 0))

    def test_rejects_malformed_worker_snapshot(self):
        with self.assertRaises(ProtocolError):
            select_worker(task(), [{"worker_id": "bad"}], now=NOW)


if __name__ == "__main__":
    unittest.main()
