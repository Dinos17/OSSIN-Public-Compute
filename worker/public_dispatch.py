"""Claim one public-safe task, persist its lease, then dispatch the public worker."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from typing import Any

from worker.github_queue import GitQueueStore
from worker.queue_store import claim_next
from worker.protocol import PROTOCOL_VERSION

PUBLIC_WORKER_ID = "ossin-public-actions"
PUBLIC_WORKER_CAPABILITIES = ["basic_processing", "http_fetch"]
PUBLIC_WORKER_CAPACITY = {"cpu_cores": 2, "memory_mb": 7168}
PUBLIC_LEASE_SECONDS = 600


def _worker_snapshot(state: dict[str, Any], now: datetime) -> dict[str, Any]:
    active = sum(
        1 for item in state["items"]
        if item["status"] == "leased"
        and item["lease"]["worker_id"] == PUBLIC_WORKER_ID
    )
    stamp = now.astimezone(timezone.utc).isoformat()
    return {
        "registration": {
            "protocol_version": PROTOCOL_VERSION,
            "worker_id": PUBLIC_WORKER_ID,
            "worker_kind": "public_actions",
            "capabilities": PUBLIC_WORKER_CAPABILITIES,
            "capacity": PUBLIC_WORKER_CAPACITY,
            "registered_at": stamp,
        },
        "available": True,
        "active_leases": active,
        "last_heartbeat_at": stamp,
        "available_resources": PUBLIC_WORKER_CAPACITY,
    }


def dispatch_next_public(repository: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Persist a public Actions lease before dispatching its workflow.

    A failed/ambiguous dispatch deliberately leaves the lease in place. The
    lease expires and is retried through the normal bounded queue lifecycle;
    immediately releasing it could create duplicate execution if GitHub
    accepted the dispatch but the client lost the response.
    """
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise RuntimeError("GH_TOKEN is required for workflow dispatch")

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("dispatch clock must include a timezone")

    workspace = os.environ.get("GITHUB_WORKSPACE", ".")
    store = GitQueueStore(workspace)
    state = store.load()
    snapshot = _worker_snapshot(state, current)
    updated, assignment = claim_next(
        state, [snapshot], now=current, lease_seconds=PUBLIC_LEASE_SECONDS
    )
    if assignment is None:
        return {"dispatched": False, "reason": "no eligible public task"}

    # Durable lease first. The workflow below is the only external side effect.
    commit = store.save(updated, message="chore(queue): lease public task before dispatch")
    task_json = json.dumps(
        assignment["task"], ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )
    command = [
        "gh", "api", "--method", "POST",
        f"repos/{repository}/actions/workflows/public-worker.yml/dispatches",
        "-f", "ref=main",
        "-f", f"inputs[work_id]={assignment['task']['work_id']}",
        "-f", f"inputs[task_json]={task_json}",
    ]
    completed = subprocess.run(
        command, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        check=False, env={**os.environ, "GH_TOKEN": token},
    )
    if completed.returncode:
        raise RuntimeError(
            "public worker dispatch failed after lease persistence; "
            f"lease will expire safely: {completed.stderr.strip()[:1000]}"
        )
    return {
        "dispatched": True,
        "work_id": assignment["task"]["work_id"],
        "attempt_id": assignment["task"]["attempt_id"],
        "worker_id": assignment["lease"]["worker_id"],
        "lease_id": assignment["lease"]["lease_id"],
        "lease_expires_at": assignment["lease"]["expires_at"],
        "queue_commit": commit,
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Dispatch the next public-safe OSSIN task.")
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY"))
    args = parser.parse_args()
    if not args.repository or "/" not in args.repository:
        raise SystemExit("GITHUB_REPOSITORY must be owner/name")
    print(json.dumps(dispatch_next_public(args.repository), sort_keys=True))


if __name__ == "__main__":
    main()
