"""Claim one private-capable task for an authenticated private worker.

The public scheduler stores only opaque private task envelopes (payload must be
empty). This workflow returns the lease assignment as a short-lived artifact;
private payload resolution remains inside the private repository.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from worker.github_queue import GitQueueStore
from worker.protocol import ProtocolError, validate_worker_registration
from worker.queue_store import claim_next

PRIVATE_WORKER_KINDS = frozenset({"private_actions", "thinkpad"})
PRIVATE_LEASE_SECONDS = 600


def build_worker_snapshot(
    registration: dict[str, Any],
    state: dict[str, Any],
    *,
    now: datetime | None = None,
    available: bool = True,
    available_resources: dict[str, int] | None = None,
) -> dict[str, Any]:
    worker = validate_worker_registration(registration)
    if worker["worker_kind"] not in PRIVATE_WORKER_KINDS:
        raise ProtocolError("private claim endpoint accepts private_actions or thinkpad workers only")
    active = sum(
        1 for item in state["items"]
        if item["status"] == "leased" and item["lease"]["worker_id"] == worker["worker_id"]
    )
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    resources = available_resources or worker["capacity"]
    return {
        "registration": worker,
        "available": available,
        "active_leases": active,
        "last_heartbeat_at": stamp,
        "available_resources": resources,
    }


def claim_private_task(
    repository: str | Path,
    registration: dict[str, Any],
    *,
    now: datetime | None = None,
    lease_seconds: int = PRIVATE_LEASE_SECONDS,
) -> dict[str, Any]:
    store = GitQueueStore(repository)
    state = store.load()
    snapshot = build_worker_snapshot(registration, state, now=now)
    updated, assignment = claim_next(state, [snapshot], now=now, lease_seconds=lease_seconds)
    if assignment is None:
        return {"claimed": False, "reason": "no eligible task"}
    commit = store.save(updated, message="chore(queue): lease task to private worker")
    return {
        "claimed": True,
        "task": assignment["task"],
        "lease": assignment["lease"],
        "queue_commit": commit,
    }


def main() -> None:
    raw = os.environ.get("OSSIN_WORKER_REGISTRATION", "")
    if not raw:
        raise SystemExit("OSSIN_WORKER_REGISTRATION is required")
    try:
        registration = json.loads(raw)
    except json.JSONDecodeError:
        raise SystemExit("OSSIN_WORKER_REGISTRATION must be valid JSON") from None
    result = claim_private_task(os.environ.get("GITHUB_WORKSPACE", "."), registration)
    Path("private-assignment.json").write_text(
        json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )
    print(json.dumps({key: value for key, value in result.items() if key != "task"}, sort_keys=True))


if __name__ == "__main__":
    main()
