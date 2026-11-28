"""Git-backed durable queue snapshots on a dedicated state branch.

Only the serialized queue snapshot is stored on the state branch. Callers must
run in the workflow's single-writer concurrency group. Pushes are fast-forward
only: a race or unexpected branch movement fails closed rather than overwriting
another writer's state.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from worker.protocol import ProtocolError
from worker.queue_store import complete, empty_state, enqueue, load_state, save_state, validate_state


class GitQueueStore:
    def __init__(
        self,
        repository: str | Path,
        *,
        branch: str = "ossin-queue-state",
        state_path: str = "state/queue.json",
        remote: str = "origin",
    ) -> None:
        self.repository = Path(repository).resolve()
        self.branch = branch
        self.state_path = Path(state_path)
        self.remote = remote
        if self.state_path.is_absolute() or ".." in self.state_path.parts:
            raise ProtocolError("state_path must stay inside the worktree")

    def _git(self, *args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            ["git", *args], cwd=cwd or self.repository, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
        if check and result.returncode:
            raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
        return result

    def _fetch(self) -> str:
        self._git("fetch", "--no-tags", self.remote, self.branch)
        result = self._git("rev-parse", f"refs/remotes/{self.remote}/{self.branch}")
        return result.stdout.strip()

    def load(self) -> dict[str, Any]:
        head = self._fetch()
        result = self._git("show", f"{head}:{self.state_path.as_posix()}", check=False)
        if result.returncode:
            raise ProtocolError("queue snapshot is missing from the state branch")
        try:
            state = json.loads(result.stdout)
        except json.JSONDecodeError:
            raise ProtocolError("queue snapshot on the state branch is invalid JSON") from None
        return validate_state(state)

    def save(self, state: dict[str, Any], *, message: str = "chore(queue): persist queue state") -> str:
        validate_state(state)
        base = self._fetch()
        with tempfile.TemporaryDirectory(prefix="ossin-queue-") as directory:
            worktree = Path(directory) / "worktree"
            self._git("worktree", "add", "--detach", str(worktree), base)
            try:
                target = worktree / self.state_path
                save_state(target, state)
                self._git("add", "--", self.state_path.as_posix(), cwd=worktree)
                diff = self._git("diff", "--cached", "--quiet", cwd=worktree, check=False)
                if diff.returncode == 0:
                    return base
                if diff.returncode != 1:
                    raise RuntimeError("could not inspect staged queue snapshot")
                self._git(
                    "-c", "user.name=OSSIN Queue Bot",
                    "-c", "user.email=ossin-queue[bot]@users.noreply.github.com",
                    "commit", "-m", message, cwd=worktree,
                )
                commit = self._git("rev-parse", "HEAD", cwd=worktree).stdout.strip()
                # No force push: non-fast-forward rejects concurrent/stale writers.
                self._git("push", self.remote, f"{commit}:refs/heads/{self.branch}", cwd=worktree)
                return commit
            finally:
                self._git("worktree", "remove", "--force", str(worktree), check=False)


def enqueue_on_github(repository: str | Path, task: dict[str, Any]) -> tuple[dict[str, Any], bool, str]:
    store = GitQueueStore(repository)
    state = store.load()
    updated, added = enqueue(state, task)
    if not added:
        return state, False, ""
    commit = store.save(updated, message="chore(queue): enqueue public-safe task")
    return updated, True, commit


def complete_on_github(
    repository: str | Path, result: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    """Validate and persist one worker result against its active queue lease."""
    store = GitQueueStore(repository)
    state = store.load()
    updated = complete(state, result)
    if updated == state:
        return state, ""
    commit = store.save(updated, message="chore(queue): ingest public worker result")
    return updated, commit


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Persist an OSSIN queue operation.")
    parser.add_argument("operation", choices=("enqueue", "complete"))
    parser.add_argument("--task-json")
    parser.add_argument("--result-file")
    parser.add_argument("--repository", default=os.environ.get("GITHUB_WORKSPACE", "."))
    args = parser.parse_args()
    if args.operation == "enqueue":
        if not args.task_json:
            raise SystemExit("--task-json is required for enqueue")
        try:
            task = json.loads(args.task_json)
        except json.JSONDecodeError:
            raise SystemExit("task-json must be valid JSON")
        _, added, commit = enqueue_on_github(args.repository, task)
        print(json.dumps({"enqueued": added, "commit": commit}, sort_keys=True))
        return
    if not args.result_file:
        raise SystemExit("--result-file is required for complete")
    try:
        result = json.loads(Path(args.result_file).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"result-file must contain valid JSON: {exc}") from None
    state, commit = complete_on_github(args.repository, result)
    item = next(item for item in state["items"] if item["task"]["work_id"] == result["work_id"])
    print(json.dumps({
        "completed": item["status"] in {"succeeded", "failed", "cancelled"},
        "status": item["status"],
        "work_id": result["work_id"],
        "commit": commit,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
