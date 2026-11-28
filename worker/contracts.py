"""Public task-type allowlist layered on the shared protocol v2 envelope."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

try:
    from .protocol import ProtocolError, validate_task_envelope
except ImportError:
    from protocol import ProtocolError, validate_task_envelope

ALLOWED_TASK_TYPES = frozenset({"system.echo", "public_web.search", "public_web.fetch"})


def validate_public_task(data: Any, expected_work_id: str | None = None) -> dict[str, Any]:
    task = validate_task_envelope(data, public_worker=True)
    if expected_work_id is not None and task["work_id"] != expected_work_id:
        raise ProtocolError("Task work_id does not match workflow correlation ID")
    if task["task_type"] not in ALLOWED_TASK_TYPES:
        raise ProtocolError("Task type is not enabled on the public worker")
    expected_capability = "basic_processing" if task["task_type"] == "system.echo" else "http_fetch"
    if task["required_capabilities"] != [expected_capability]:
        raise ProtocolError("Task capabilities do not match the allowlisted task type")

    payload = task["payload"]
    if task["task_type"] == "system.echo":
        if set(payload) != {"message"} or not isinstance(payload.get("message"), str) or len(payload["message"]) > 2000:
            raise ProtocolError("system.echo payload must contain only a message of at most 2000 characters")
    elif task["task_type"] == "public_web.search":
        if set(payload) != {"query", "limit"}:
            raise ProtocolError("public_web.search payload must contain only query and limit")
        if not isinstance(payload["query"], str) or not 1 <= len(payload["query"].strip()) <= 300:
            raise ProtocolError("Search query must contain 1 to 300 characters")
        if not isinstance(payload["limit"], int) or isinstance(payload["limit"], bool) or not 1 <= payload["limit"] <= 10:
            raise ProtocolError("Search result limit must be an integer from 1 to 10")
    else:
        if set(payload) != {"urls"} or not isinstance(payload["urls"], list) or not 1 <= len(payload["urls"]) <= 3:
            raise ProtocolError("public_web.fetch requires between 1 and 3 URLs")
        from urllib.parse import urlsplit
        for url in payload["urls"]:
            if not isinstance(url, str) or len(url) > 2048:
                raise ProtocolError("Each source URL must be a string no longer than 2048 characters")
            parsed = urlsplit(url)
            if parsed.scheme != "https" or parsed.hostname not in {"en.wikipedia.org", "www.gov.uk"}:
                raise ProtocolError("Only HTTPS URLs from en.wikipedia.org and www.gov.uk are accepted")
            if parsed.username or parsed.password or parsed.port not in (None, 443):
                raise ProtocolError("URL credentials and non-standard ports are not allowed")
    return task


def make_result(*, task: dict[str, Any], status: str, worker_id: str,
                started_at: datetime, output: dict[str, Any] | None = None,
                provenance: list[dict[str, Any]] | None = None,
                error_summary: str | None = None) -> dict[str, Any]:
    return {
        "protocol_version": task["protocol_version"],
        "work_id": task["work_id"],
        "attempt_id": task["attempt_id"],
        "worker_id": worker_id,
        "status": status,
        "started_at": started_at.astimezone(timezone.utc).isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "output": output or {},
        "provenance": provenance or [],
        "error_summary": error_summary,
    }
