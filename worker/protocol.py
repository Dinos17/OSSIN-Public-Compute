"""Shared OSSIN v2 protocol primitives for tasks, workers, leases, and results.

This module defines the cross-repository wire contract. It does not implement
scheduling, persistence, authentication, or task execution.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from uuid import UUID

PROTOCOL_VERSION = "2.0"
MAX_ENVELOPE_BYTES = 16_384
MAX_RESULT_BYTES = 65_536
MAX_TIMEOUT_SECONDS = 300
MAX_LEASE_SECONDS = 900
MAX_CAPABILITIES = 16
ALLOWED_CAPABILITIES = frozenset({
    "basic_processing",
    "http_fetch",
    "local_inference",
})
ALLOWED_WORKER_KINDS = frozenset({
    "public_actions",
    "private_actions",
    "thinkpad",
})
ALLOWED_RESULT_STATUSES = frozenset({
    "succeeded",
    "failed",
    "cancelled",
})

class ProtocolError(ValueError):
    """Raised when a v2 protocol message is invalid."""

def _object(value: Any, label: str, keys: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ProtocolError(f"{label} must be an object")
    if set(value) != keys:
        raise ProtocolError(f"{label} has missing or unsupported fields")
    return value

def _uuid(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ProtocolError(f"{label} must be a UUID")
    try:
        parsed = UUID(value)
    except (TypeError, ValueError, AttributeError):
        raise ProtocolError(f"{label} must be a UUID") from None
    if str(parsed) != value.lower():
        raise ProtocolError(f"{label} must use canonical UUID format")
    return value

def _text(value: Any, label: str, maximum: int, *, minimum: int = 1) -> str:
    if not isinstance(value, str) or not minimum <= len(value) <= maximum:
        raise ProtocolError(f"{label} must be a string of {minimum} to {maximum} characters")
    return value

def _timestamp(value: Any, label: str) -> datetime:
    if not isinstance(value, str):
        raise ProtocolError(f"{label} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ProtocolError(f"{label} must be a valid ISO-8601 timestamp") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ProtocolError(f"{label} must include a timezone")
    return parsed

def _bounded_int(value: Any, label: str, minimum: int, maximum: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
        raise ProtocolError(f"{label} must be an integer from {minimum} to {maximum}")
    return value

def _size(value: Any, label: str, maximum: int) -> None:
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError):
        raise ProtocolError(f"{label} must be JSON serializable") from None
    if len(encoded) > maximum:
        raise ProtocolError(f"{label} exceeds {maximum} bytes")

def _capabilities(value: Any) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_CAPABILITIES:
        raise ProtocolError("capabilities must be a bounded list")
    if any(not isinstance(item, str) or item not in ALLOWED_CAPABILITIES for item in value):
        raise ProtocolError("capabilities contains an unsupported capability")
    if len(set(value)) != len(value):
        raise ProtocolError("capabilities must not contain duplicates")
    return value

def validate_task_envelope(data: Any, *, public_worker: bool = False) -> dict[str, Any]:
    """Validate a v2 task envelope; public workers may accept public data only."""
    keys = {
        "protocol_version", "work_id", "attempt_id", "idempotency_key",
        "task_type", "data_classification", "required_capabilities",
        "resource_request", "timeout_seconds", "created_at",
        "lease_expires_at", "payload",
    }
    task = _object(data, "task", keys)
    if task["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError(f"protocol_version must be {PROTOCOL_VERSION}")
    _uuid(task["work_id"], "work_id")
    _uuid(task["attempt_id"], "attempt_id")
    _text(task["idempotency_key"], "idempotency_key", 128)
    task_type = _text(task["task_type"], "task_type", 80)
    if not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", task_type):
        raise ProtocolError("task_type must be a namespaced identifier")
    classification = task["data_classification"]
    if classification not in {"public", "private"}:
        raise ProtocolError("data_classification must be public or private")
    if public_worker and classification != "public":
        raise ProtocolError("public workers reject private-classified tasks")
    _capabilities(task["required_capabilities"])
    resources = _object(
        task["resource_request"], "resource_request",
        {"cpu_cores", "memory_mb", "max_output_bytes"},
    )
    _bounded_int(resources["cpu_cores"], "cpu_cores", 1, 64)
    _bounded_int(resources["memory_mb"], "memory_mb", 128, 1_048_576)
    _bounded_int(resources["max_output_bytes"], "max_output_bytes", 1, MAX_RESULT_BYTES)
    _bounded_int(task["timeout_seconds"], "timeout_seconds", 1, MAX_TIMEOUT_SECONDS)
    created = _timestamp(task["created_at"], "created_at")
    expires = _timestamp(task["lease_expires_at"], "lease_expires_at")
    if expires <= created:
        raise ProtocolError("lease_expires_at must be later than created_at")
    if (expires - created).total_seconds() > MAX_LEASE_SECONDS:
        raise ProtocolError("task lease duration exceeds the protocol maximum")
    if not isinstance(task["payload"], dict):
        raise ProtocolError("payload must be an object")
    _size(task, "task envelope", MAX_ENVELOPE_BYTES)
    return task

def validate_worker_registration(data: Any) -> dict[str, Any]:
    keys = {
        "protocol_version", "worker_id", "worker_kind", "capabilities",
        "capacity", "registered_at",
    }
    worker = _object(data, "worker registration", keys)
    if worker["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError(f"protocol_version must be {PROTOCOL_VERSION}")
    _text(worker["worker_id"], "worker_id", 128)
    if worker["worker_kind"] not in ALLOWED_WORKER_KINDS:
        raise ProtocolError("worker_kind is not supported")
    _capabilities(worker["capabilities"])
    capacity = _object(worker["capacity"], "capacity", {"cpu_cores", "memory_mb"})
    _bounded_int(capacity["cpu_cores"], "capacity.cpu_cores", 1, 64)
    _bounded_int(capacity["memory_mb"], "capacity.memory_mb", 128, 1_048_576)
    _timestamp(worker["registered_at"], "registered_at")
    _size(worker, "worker registration", 4096)
    return worker

def validate_lease(data: Any) -> dict[str, Any]:
    keys = {
        "protocol_version", "work_id", "attempt_id", "worker_id",
        "lease_id", "issued_at", "expires_at",
    }
    lease = _object(data, "lease", keys)
    if lease["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError(f"protocol_version must be {PROTOCOL_VERSION}")
    _uuid(lease["work_id"], "work_id")
    _uuid(lease["attempt_id"], "attempt_id")
    _uuid(lease["lease_id"], "lease_id")
    _text(lease["worker_id"], "worker_id", 128)
    issued = _timestamp(lease["issued_at"], "issued_at")
    expires = _timestamp(lease["expires_at"], "expires_at")
    duration = (expires - issued).total_seconds()
    if duration <= 0 or duration > MAX_LEASE_SECONDS:
        raise ProtocolError("lease expiry must be within the allowed lease duration")
    return lease

def validate_result_envelope(data: Any) -> dict[str, Any]:
    keys = {
        "protocol_version", "work_id", "attempt_id", "worker_id",
        "status", "started_at", "completed_at", "output",
        "provenance", "error_summary",
    }
    result = _object(data, "result", keys)
    if result["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError(f"protocol_version must be {PROTOCOL_VERSION}")
    _uuid(result["work_id"], "work_id")
    _uuid(result["attempt_id"], "attempt_id")
    _text(result["worker_id"], "worker_id", 128)
    if result["status"] not in ALLOWED_RESULT_STATUSES:
        raise ProtocolError("result status is not supported")
    started = _timestamp(result["started_at"], "started_at")
    completed = _timestamp(result["completed_at"], "completed_at")
    if completed < started:
        raise ProtocolError("completed_at must not precede started_at")
    if not isinstance(result["output"], dict):
        raise ProtocolError("output must be an object")
    if not isinstance(result["provenance"], list) or len(result["provenance"]) > 20:
        raise ProtocolError("provenance must be a list of at most 20 entries")
    if any(not isinstance(item, dict) for item in result["provenance"]):
        raise ProtocolError("each provenance entry must be an object")
    error = result["error_summary"]
    if error is not None and (not isinstance(error, str) or len(error) > 1000):
        raise ProtocolError("error_summary must be null or at most 1000 characters")
    _size(result, "result envelope", MAX_RESULT_BYTES)
    return result
