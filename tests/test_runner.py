import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from worker.protocol import PROTOCOL_VERSION

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNNER = REPO_ROOT / "worker" / "runner.py"


class PublicRunnerTests(unittest.TestCase):
    def valid_task(self):
        return {
            "protocol_version": PROTOCOL_VERSION,
            "work_id": str(uuid4()),
            "attempt_id": str(uuid4()),
            "idempotency_key": "runner-test-" + str(uuid4()),
            "task_type": "system.echo",
            "data_classification": "public",
            "required_capabilities": ["basic_processing"],
            "resource_request": {"cpu_cores": 1, "memory_mb": 256, "max_output_bytes": 4096},
            "timeout_seconds": 30,
            "created_at": "2026-11-28T12:00:00+00:00",
            "lease_expires_at": "2026-11-28T12:05:00+00:00",
            "payload": {"message": "public runner smoke test"},
        }

    def run_worker(self, task, expected_work_id=None):
        with tempfile.TemporaryDirectory() as directory:
            task_path = Path(directory) / "task.json"
            result_path = Path(directory) / "result.json"
            task_path.write_text(json.dumps(task), encoding="utf-8")
            expected = expected_work_id or task["work_id"]
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--task-file", str(task_path),
                 "--result-file", str(result_path), "--expected-work-id", expected],
                cwd=REPO_ROOT, capture_output=True, text=True, check=False,
                env={**os.environ, "OSSIN_ASSIGNED_WORKER_ID": "public-worker"},
            )
            result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else None
            return completed, result

    def test_runner_executes_allowlisted_echo_and_writes_v2_result(self):
        task = self.valid_task()
        completed, result = self.run_worker(task)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(result["protocol_version"], PROTOCOL_VERSION)
        self.assertEqual(result["work_id"], task["work_id"])
        self.assertEqual(result["attempt_id"], task["attempt_id"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["worker_id"], "public-worker")
        self.assertEqual(result["output"]["message"], "public runner smoke test")

    def test_runner_rejects_private_task_before_execution(self):
        task = self.valid_task()
        task["data_classification"] = "private"
        completed, result = self.run_worker(task)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIsNone(result)

    def test_runner_rejects_work_id_mismatch(self):
        task = self.valid_task()
        completed, result = self.run_worker(task, str(uuid4()))
        self.assertNotEqual(completed.returncode, 0)
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
