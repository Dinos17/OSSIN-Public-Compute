"""Versioned queue state and lease transitions for OSSIN.

Persistence is a JSON snapshot. A caller must commit the snapshot using a
compare-and-swap GitHub Contents API update; serialize writers with one
scheduler workflow concurrency group. This module performs no network calls.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from worker.contracts import validate_public_task
from worker.protocol import (
    MAX_LEASE_SECONDS,
    PROTOCOL_VERSION,
    ProtocolError,
    validate_lease,
    validate_result_envelope,
    validate_task_envelope,
)
from worker.scheduler import select_worker

STATE_VERSION = 1
TERMINAL_STATES = frozenset({"succeeded", "failed", "cancelled"})
MAX_ATTEMPTS = 3


def empty_state() -> dict[str, Any]:
    return {"state_version": STATE_VERSION, "protocol_version": PROTOCOL_VERSION, "items": []}


def _now(value: datetime | None = None) -> datetime:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ProtocolError("queue clock must include a timezone")
    return current.astimezone(timezone.utc)


def _private_payload_guard(task: dict[str, Any]) -> None:
    if task["data_classification"] == "private" and task["payload"] != {}:
        raise ProtocolError("private queue records must not contain task payloads")


def validate_state(state: Any) -> dict[str, Any]:
    if not isinstance(state, dict) or set(state) != {"state_version", "protocol_version", "items"}:
        raise ProtocolError("queue state has missing or unsupported fields")
    if state["state_version"] != STATE_VERSION or state["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError("unsupported queue state or protocol version")
    if not isinstance(state["items"], list) or len(state["items"]) > 10000:
        raise ProtocolError("queue items must be a list of at most 10000 records")

    seen_work: set[str] = set()
    seen_idempotency: set[str] = set()
    for item in state["items"]:
        required = {"task", "status", "attempt_count", "lease", "result", "updated_at"}
        if not isinstance(item, dict) or set(item) != required:
            raise ProtocolError("queue item has missing or unsupported fields")
        task = validate_task_envelope(item["task"])
        _private_payload_guard(task)
        if task["data_classification"] == "public":
            validate_public_task(task)
        if task["work_id"] in seen_work or task["idempotency_key"] in seen_idempotency:
            raise ProtocolError("queue contains duplicate work IDs or idempotency keys")
        seen_work.add(task["work_id"])
        seen_idempotency.add(task["idempotency_key"])
        if item["status"] not in {"queued", "leased", *TERMINAL_STATES}:
            raise ProtocolError("unsupported queue item status")
        count = item["attempt_count"]
        if not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= MAX_ATTEMPTS:
            raise ProtocolError("attempt_count is outside the allowed range")
        if item["status"] == "leased":
            lease = validate_lease(item["lease"])
            if lease["work_id"] != task["work_id"]:
                raise ProtocolError("lease work_id does not match queued task")
        elif item["lease"] is not None:
            raise ProtocolError("only leased records may contain a lease")
        if item["result"] is not None:
            result = validate_result_envelope(item["result"])
            if result["work_id"] != task["work_id"]:
                raise ProtocolError("result work_id does not match queued task")
            if task["data_classification"] == "private" and (
                result["output"] != {} or result["provenance"] != [] or result["error_summary"] is not None
            ):
                raise ProtocolError("private queue results must not contain output, provenance, or error details")
        _now(datetime.fromisoformat(item["updated_at"].replace("Z", "+00:00")))
    return state


def enqueue(state: dict[str, Any], task: dict[str, Any], *, now: datetime | None = None) -> tuple[dict[str, Any], bool]:
    validate_state(state)
    validate_task_envelope(task)
    _private_payload_guard(task)
    if task["data_classification"] == "public":
        validate_public_task(task)
    for existing in state["items"]:
        old = existing["task"]
        if old["work_id"] == task["work_id"] or old["idempotency_key"] == task["idempotency_key"]:
            if old != task:
                raise ProtocolError("idempotency collision: existing task differs")
            return state, False
    updated = {
        "task": task,
        "status": "queued",
        "attempt_count": 0,
        "lease": None,
        "result": None,
        "updated_at": _now(now).isoformat(),
    }
    new_state = {**state, "items": [*state["items"], updated]}
    validate_state(new_state)
    return new_state, True


def expire_leases(state: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    validate_state(state)
    current = _now(now)
    items = []
    for original in state["items"]:
        item = dict(original)
        if item["status"] == "leased":
            expires = datetime.fromisoformat(item["lease"]["expires_at"].replace("Z", "+00:00"))
            if expires <= current:
                item["lease"] = None
                item["status"] = "failed" if item["attempt_count"] >= MAX_ATTEMPTS else "queued"
                item["updated_at"] = current.isoformat()
        items.append(item)
    result = {**state, "items": items}
    validate_state(result)
    return result


def claim_next(
    state: dict[str, Any],
    workers: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    lease_seconds: int = 300,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    current = _now(now)
    state = expire_leases(state, now=current)
    for index, item in enumerate(state["items"]):
        if item["status"] != "queued":
            continue
        if item["attempt_count"] >= MAX_ATTEMPTS:
            continue
        attempt_task = dict(item["task"])
        attempt_task["attempt_id"] = str(uuid4())
        lease = select_worker(attempt_task, workers, now=current, lease_seconds=lease_seconds)
        if lease is None:
            continue
        updated_item = dict(item)
        updated_item["task"] = attempt_task
        updated_item["status"] = "leased"
        updated_item["attempt_count"] += 1
        updated_item["lease"] = lease
        updated_item["updated_at"] = current.isoformat()
        items = list(state["items"])
        items[index] = updated_item
        new_state = {**state, "items": items}
        validate_state(new_state)
        return new_state, {"task": attempt_task, "lease": lease}
    return state, None


def complete(
    state: dict[str, Any],
    result: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    validate_state(state)
    validate_result_envelope(result)
    current = _now(now)
    items = []
    matched = False
    for original in state["items"]:
        item = dict(original)
        if item["task"]["work_id"] == result["work_id"]:
            if matched:
                raise ProtocolError("duplicate work ID in queue")
            matched = True
            lease = item["lease"]
            if item["status"] in TERMINAL_STATES:
                if item["result"] == result:
                    return state
                raise ProtocolError("task is already terminal with a different result")
            if item["status"] != "leased" or lease is None:
                raise ProtocolError("result received for a task without an active lease")
            if result["attempt_id"] != lease["attempt_id"] or result["worker_id"] != lease["worker_id"]:
                raise ProtocolError("result does not match the active lease")
            expires = datetime.fromisoformat(lease["expires_at"].replace("Z", "+00:00"))
            if current > expires:
                raise ProtocolError("result arrived after its lease expired")
            if item["task"]["data_classification"] == "private" and (
                result["output"] != {} or result["provenance"] != [] or result["error_summary"] is not None
            ):
                raise ProtocolError("private queue results must contain no output, provenance, or error details")
            item["status"] = result["status"]
            item["lease"] = None
            item["result"] = result
            item["updated_at"] = current.isoformat()
        items.append(item)
    if not matched:
        raise ProtocolError("result work_id is not present in the queue")
    new_state = {**state, "items": items}
    validate_state(new_state)
    return new_state


def save_state(path: str | Path, state: dict[str, Any]) -> None:
    """Atomically write a validated snapshot to a local working tree."""
    validate_state(state)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_state(path: str | Path) -> dict[str, Any]:
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return empty_state()
    except (OSError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"cannot read queue state: {exc}") from None
    return validate_state(state)
