"""Strict, dependency-free task contracts for the public OSSIN worker.

This is intentionally compatible in shape with OSSIN TaskRequest/TaskResult,
but uses contract version 1.1 to identify the public_compute execution target.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

CONTRACT_VERSION = "1.1"
MAX_TASK_JSON_BYTES = 16_384
MAX_OUTPUT_JSON_BYTES = 65_536
MAX_TIMEOUT_SECONDS = 300
ALLOWED_CAPABILITIES = frozenset({"basic_processing"})
ALLOWED_TASK_TYPES = frozenset({"system.echo"})


class ContractError(ValueError):
    """Raised when an incoming task violates the public worker contract."""


def _is_string(value: Any, *, minimum: int = 1, maximum: int = 256) -> bool:
    return isinstance(value, str) and minimum <= len(value) <= maximum


def validate_task(data: Any, expected_task_id: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ContractError("Task must be a JSON object")
    allowed = {
        "task_id", "contract_version", "agent_id", "task_type",
        "execution_target", "required_capabilities", "payload",
        "created_at", "timeout_seconds",
    }
    if set(data) - allowed:
        raise ContractError("Task contains unsupported fields")
    if data.get("contract_version") != CONTRACT_VERSION:
        raise ContractError(f"Unsupported contract version; expected {CONTRACT_VERSION}")
    task_id = data.get("task_id")
    try:
        UUID(task_id)
    except (TypeError, ValueError, AttributeError):
        raise ContractError("task_id must be a UUID") from None
    if task_id != expected_task_id:
        raise ContractError("Task ID does not match workflow correlation ID")
    if not _is_string(data.get("agent_id"), maximum=80):
        raise ContractError("agent_id must be a non-empty string of at most 80 characters")
    task_type = data.get("task_type")
    if task_type not in ALLOWED_TASK_TYPES:
        raise ContractError("Task type is not enabled on the public worker")
    if data.get("execution_target") != "public_compute":
        raise ContractError("Task execution_target must be public_compute")
    capabilities = data.get("required_capabilities", [])
    if not isinstance(capabilities, list) or not all(isinstance(x, str) for x in capabilities):
        raise ContractError("required_capabilities must be a list of strings")
    if not set(capabilities).issubset(ALLOWED_CAPABILITIES):
        raise ContractError("Task requests unsupported worker capabilities")
    payload = data.get("payload", {})
    if not isinstance(payload, dict) or set(payload) != {"message"}:
        raise ContractError("system.echo payload must contain only message")
    if not isinstance(payload.get("message"), str) or len(payload["message"]) > 2000:
        raise ContractError("payload.message must be a string of at most 2000 characters")
    timeout = data.get("timeout_seconds", 60)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_TIMEOUT_SECONDS:
        raise ContractError("timeout_seconds must be an integer from 1 to 300")
    created_at = data.get("created_at")
    if not isinstance(created_at, str):
        raise ContractError("created_at must be an ISO-8601 string")
    try:
        datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        raise ContractError("created_at must be a valid ISO-8601 timestamp") from None
    return data


def make_result(
    *, task_id: str, status: str, worker_id: str,
    started_at: datetime, output: dict[str, Any] | None = None,
    error_summary: str | None = None,
) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "contract_version": CONTRACT_VERSION,
        "status": status,
        "worker_id": worker_id,
        "execution_environment": "public_compute",
        "started_at": started_at.astimezone(timezone.utc).isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "output": output or {},
        "provenance": [],
        "error_summary": error_summary,
    }
