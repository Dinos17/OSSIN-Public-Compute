"""Strict task contracts for the public OSSIN worker."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

CONTRACT_VERSION = "1.1"
MAX_TASK_JSON_BYTES = 16_384
MAX_OUTPUT_JSON_BYTES = 65_536
MAX_TIMEOUT_SECONDS = 300
ALLOWED_CAPABILITIES = frozenset({"basic_processing", "http_fetch"})
ALLOWED_TASK_TYPES = frozenset({"system.echo", "public_web.search", "public_web.fetch"})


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
    expected_capability = "basic_processing" if task_type == "system.echo" else "http_fetch"
    if set(capabilities) != {expected_capability}:
        raise ContractError("Task capabilities do not match the allowlisted task type")

    payload = data.get("payload")
    if not isinstance(payload, dict):
        raise ContractError("Task payload must be an object")
    if task_type == "system.echo":
        if set(payload) != {"message"} or not isinstance(payload.get("message"), str) or len(payload["message"]) > 2000:
            raise ContractError("system.echo payload must contain only a message of at most 2000 characters")
    elif task_type == "public_web.search":
        if set(payload) != {"query", "limit"}:
            raise ContractError("public_web.search payload must contain only query and limit")
        if not isinstance(payload["query"], str) or not 1 <= len(payload["query"].strip()) <= 300:
            raise ContractError("Search query must contain 1 to 300 characters")
        if not isinstance(payload["limit"], int) or isinstance(payload["limit"], bool) or not 1 <= payload["limit"] <= 10:
            raise ContractError("Search result limit must be an integer from 1 to 10")
    else:
        if set(payload) != {"urls"} or not isinstance(payload["urls"], list) or not 1 <= len(payload["urls"]) <= 3:
            raise ContractError("public_web.fetch requires between 1 and 3 URLs")
        for url in payload["urls"]:
            if not isinstance(url, str) or len(url) > 2048:
                raise ContractError("Each source URL must be a string no longer than 2048 characters")
            from urllib.parse import urlsplit
            parsed = urlsplit(url)
            if parsed.scheme != "https" or parsed.hostname not in {"en.wikipedia.org", "www.gov.uk"}:
                raise ContractError("Only HTTPS URLs from en.wikipedia.org and www.gov.uk are accepted")
            if parsed.username or parsed.password or parsed.port not in (None, 443):
                raise ContractError("URL credentials and non-standard ports are not allowed")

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
    provenance: list[dict[str, Any]] | None = None,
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
        "provenance": provenance or [],
        "error_summary": error_summary,
    }
