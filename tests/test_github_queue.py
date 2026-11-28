import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from worker.github_queue import GitQueueStore
from worker.protocol import PROTOCOL_VERSION
from worker.queue_store import empty_state, enqueue


NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
STAMP = NOW.isoformat()


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()


def make_task():
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": str(uuid4()),
        "attempt_id": str(uuid4()),
        "idempotency_key": "github-queue-" + str(uuid4()),
        "task_type": "system.echo",
        "data_classification": "public",
        "required_capabilities": ["basic_processing"],
        "resource_request": {"cpu_cores": 1, "memory_mb": 256, "max_output_bytes": 4096},
        "timeout_seconds": 60,
        "created_at": STAMP,
        "lease_expires_at": "2026-11-28T12:05:00+00:00",
        "payload": {"message": "public-safe"},
    }


class GitQueueStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.remote = root / "remote.git"
        self.repo = root / "repo"
        self.remote.mkdir()
        subprocess.run(["git", "init", "--bare", str(self.remote)], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.repo.mkdir()
        git("init", cwd=self.repo)
        git("config", "user.name", "Test", cwd=self.repo)
        git("config", "user.email", "test@example.invalid", cwd=self.repo)
        (self.repo / "state").mkdir()
        (self.repo / "state" / "queue.json").write_text(
            __import__("json").dumps(empty_state()) + "\n", encoding="utf-8"
        )
        git("add", "state/queue.json", cwd=self.repo)
        git("commit", "-m", "initial queue snapshot", cwd=self.repo)
        git("branch", "-M", "ossin-queue-state", cwd=self.repo)
        git("remote", "add", "origin", str(self.remote), cwd=self.repo)
        git("push", "-u", "origin", "ossin-queue-state", cwd=self.repo)
        self.store = GitQueueStore(self.repo)

    def tearDown(self):
        self.temp.cleanup()

    def test_round_trip_persists_snapshot_to_state_branch(self):
        state, added = enqueue(empty_state(), make_task(), now=NOW)
        commit = self.store.save(state)
        self.assertTrue(commit)
        loaded = self.store.load()
        self.assertEqual(loaded, state)

    def test_second_writer_loads_latest_committed_snapshot(self):
        first, _ = enqueue(empty_state(), make_task(), now=NOW)
        self.store.save(first)
        second_task = make_task()
        second, _ = enqueue(self.store.load(), second_task, now=NOW)
        self.store.save(second)
        self.assertEqual(len(self.store.load()["items"]), 2)

    def test_noop_save_does_not_create_commit(self):
        before = self.store._fetch()
        after = self.store.save(empty_state())
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
