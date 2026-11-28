"""Deterministic, side-effect-free worker selection for OSSIN protocol v2."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from worker.protocol import (
    ALLOWED_WORKER_KINDS,
    MAX_LEASE_SECONDS,
    PROTOCOL_VERSION,
    ProtocolError,
    validate_task_envelope,
    validate_worker_registration,
)

HEARTBEAT_TTL_SECONDS = 120
MAX_ACTIVE_LEASES_PER_WORKER = 8
WORKER_PREFERENCE = {
    "public_actions": 0,
    "private_actions": 1,
    "thinkpad": 2,
}


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ProtocolError("scheduler time must include a timezone")
    return value.astimezone(timezone.utc)


def select_worker(
    task: dict[str, Any],
    workers: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    lease_seconds: int = 300,
) -> dict[str, Any] | None:
    """Choose one eligible worker and create a lease; return None if none qualify.

    Each worker snapshot has exactly:
      registration, available, active_leases, last_heartbeat_at,
      available_resources (cpu_cores, memory_mb).

    This function does not persist leases or dispatch work. The caller must
    atomically persist the returned lease before making it visible.
    """
    validate_task_envelope(task)
    if not isinstance(workers, list):
        raise ProtocolError("workers must be a list")
    if not isinstance(lease_seconds, int) or isinstance(lease_seconds, bool):
        raise ProtocolError("lease_seconds must be an integer")
    if not 1 <= lease_seconds <= MAX_LEASE_SECONDS:
        raise ProtocolError("lease_seconds is outside the allowed range")

    current = _utc(now or datetime.now(timezone.utc))
    required = task["required_capabilities"]
    request = task["resource_request"]
    candidates: list[tuple[tuple[float, float, int], dict[str, Any]]] = []

    for snapshot in workers:
        expected = {
            "registration", "available", "active_leases",
            "last_heartbeat_at", "available_resources",
        }
        if not isinstance(snapshot, dict) or set(snapshot) != expected:
            raise ProtocolError("worker snapshot has missing or unsupported fields")

        registration = validate_worker_registration(snapshot["registration"])
        kind = registration["worker_kind"]
        if kind not in ALLOWED_WORKER_KINDS:
            continue
        if task["data_classification"] == "private" and kind == "public_actions":
            continue
        if not snapshot["available"]:
            if not isinstance(snapshot["available"], bool):
                raise ProtocolError("worker available must be boolean")
            continue
        if not isinstance(snapshot["available"], bool):
            raise ProtocolError("worker available must be boolean")

        active = snapshot["active_leases"]
        if not isinstance(active, int) or isinstance(active, bool) or not 0 <= active <= MAX_ACTIVE_LEASES_PER_WORKER:
            raise ProtocolError("active_leases must be an integer from 0 to 8")
        if active >= MAX_ACTIVE_LEASES_PER_WORKER:
            continue

        heartbeat = _parse_time(snapshot["last_heartbeat_at"])
        if heartbeat.tzinfo is None or heartbeat.utcoffset() is None:
            raise ProtocolError("last_heartbeat_at must include a timezone")
        age = (current - heartbeat.astimezone(timezone.utc)).total_seconds()
        if age < -30 or age > HEARTBEAT_TTL_SECONDS:
            continue

        if not set(required).issubset(set(registration["capabilities"])):
            continue

        free = snapshot["available_resources"]
        if not isinstance(free, dict) or set(free) != {"cpu_cores", "memory_mb"}:
            raise ProtocolError("available_resources must contain cpu_cores and memory_mb")
        cpu = free["cpu_cores"]
        memory = free["memory_mb"]
        if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in (cpu, memory)):
            raise ProtocolError("available resource values must be non-negative integers")
        if cpu < request["cpu_cores"] or memory < request["memory_mb"]:
            continue

        cpu_load = 1 - (cpu / registration["capacity"]["cpu_cores"])
        memory_load = 1 - (memory / registration["capacity"]["memory_mb"])
        score = (max(cpu_load, memory_load), cpu_load + memory_load, WORKER_PREFERENCE[kind])
        candidates.append((score, registration))

    if not candidates:
        return None

    candidates.sort(key=lambda item: item[0])
    selected = candidates[0][1]
    issued = current
    expires = issued + timedelta(seconds=lease_seconds)
    return {
        "protocol_version": PROTOCOL_VERSION,
        "work_id": task["work_id"],
        "attempt_id": task["attempt_id"],
        "worker_id": selected["worker_id"],
        "lease_id": str(uuid4()),
        "issued_at": issued.isoformat(),
        "expires_at": expires.isoformat(),
    }
