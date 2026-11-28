"""Execute public-safe protocol v2 tasks using explicit allowlists."""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

try:
    from .contracts import make_result, validate_public_task
    from .protocol import MAX_ENVELOPE_BYTES, MAX_RESULT_BYTES, validate_result_envelope
    from .public_web import fetch_public_pages, search_public_sources
except ImportError:
    from contracts import make_result, validate_public_task
    from protocol import MAX_ENVELOPE_BYTES, MAX_RESULT_BYTES, validate_result_envelope
    from public_web import fetch_public_pages, search_public_sources


def execute(task: dict) -> tuple[dict, list[dict]]:
    task_type = task["task_type"]
    payload = task["payload"]
    if task_type == "system.echo":
        return {"task_type": task_type, "message": payload["message"]}, []
    if task_type == "public_web.search":
        result = search_public_sources(payload["query"], payload["limit"])
        return result, result.pop("_provenance", [])
    if task_type == "public_web.fetch":
        result = fetch_public_pages(payload["urls"])
        return result, result.pop("_provenance", [])
    raise ValueError("No handler is enabled for this task type")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-file", required=True)
    parser.add_argument("--result-file", required=True)
    parser.add_argument("--expected-work-id", required=True)
    args = parser.parse_args()

    raw = Path(args.task_file).read_bytes()
    if len(raw) > MAX_ENVELOPE_BYTES:
        raise SystemExit("Task input exceeds protocol envelope limit")
    task = validate_public_task(json.loads(raw), args.expected_work_id)

    started_at = datetime.now(timezone.utc)
    worker_id = os.environ.get("OSSIN_ASSIGNED_WORKER_ID", "ossin-public-actions")
    try:
        output, provenance = execute(task)
        result = make_result(task=task, status="succeeded", worker_id=worker_id,
                             started_at=started_at, output=output, provenance=provenance)
        exit_code = 0
    except Exception as exc:
        result = make_result(task=task, status="failed", worker_id=worker_id,
                             started_at=started_at,
                             error_summary=f"{type(exc).__name__}: {exc}"[:1000])
        exit_code = 1

    validate_result_envelope(result)
    encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_RESULT_BYTES:
        raise SystemExit("Generated result exceeds protocol result limit")
    Path(args.result_file).write_bytes(encoded + b"\n")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
