import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from worker.contracts import CONTRACT_VERSION


REPO_ROOT = Path(__file__).resolve().parents[1]
RUNNER = REPO_ROOT / "worker" / "runner.py"


class PublicRunnerTests(unittest.TestCase):
    def run_worker(self, task):
        with tempfile.TemporaryDirectory() as directory:
            task_path = Path(directory) / "task.json"
            result_path = Path(directory) / "result.json"
            task_path.write_text(json.dumps(task), encoding="utf-8")
            completed = subprocess.run(
                [
                    sys.executable,
                    str(RUNNER),
                    "--task-file",
                    str(task_path),
                    "--result-file",
                    str(result_path),
                    "--expected-task-id",
                    task["task_id"],
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertTrue(result_path.exists(), completed.stderr)
            result = json.loads(result_path.read_text(encoding="utf-8"))
            return completed, result

    def valid_task(self):
        return {
            "task_id": str(uuid4()),
            "contract_version": CONTRACT_VERSION,
            "agent_id": "runner-test",
            "task_type": "system.echo",
            "execution_target": "public_compute",
            "required_capabilities": ["basic_processing"],
            "payload": {"message": "public runner smoke test"},
            "created_at": "2026-11-28T12:00:00+00:00",
            "timeout_seconds": 30,
        }

    def test_runner_executes_allowlisted_echo_and_writes_result(self):
        task = self.valid_task()
        completed, result = self.run_worker(task)

        self.assertEqual(completed.returncode, 0)
        self.assertEqual(result["task_id"], task["task_id"])
        self.assertEqual(result["contract_version"], CONTRACT_VERSION)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["execution_environment"], "public_compute")
        self.assertEqual(
            result["output"],
            {
                "task_type": "system.echo",
                "message": "public runner smoke test",
            },
        )

    def test_runner_writes_correlated_failure_for_rejected_task(self):
        task = self.valid_task()
        task["execution_target"] = "private"
        completed, result = self.run_worker(task)

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(result["task_id"], task["task_id"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("execution_target", result["error_summary"])

    def test_runner_rejects_task_id_mismatch(self):
        task = self.valid_task()
        expected_id = str(uuid4())

        with tempfile.TemporaryDirectory() as directory:
            task_path = Path(directory) / "task.json"
            result_path = Path(directory) / "result.json"
            task_path.write_text(json.dumps(task), encoding="utf-8")
            completed = subprocess.run(
                [
                    sys.executable,
                    str(RUNNER),
                    "--task-file",
                    str(task_path),
                    "--result-file",
                    str(result_path),
                    "--expected-task-id",
                    expected_id,
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            result = json.loads(result_path.read_text(encoding="utf-8"))

        self.assertEqual(completed.returncode, 1)
        self.assertEqual(result["task_id"], expected_id)
        self.assertEqual(result["status"], "failed")
        self.assertIn("correlation", result["error_summary"].lower())


if __name__ == "__main__":
    unittest.main()
