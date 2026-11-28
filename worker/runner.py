"""Execute the public worker's explicitly allowlisted tasks."""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from contracts import (
    MAX_OUTPUT_JSON_BYTES,
    MAX_TASK_JSON_BYTES,
    ContractError,
    make_result,
    validate_task,
)
from public_web import fetch_public_pages, search_public_sources


def execute(task: dict) -> tuple[dict, list[dict]]:
    task_type = task["task_type"]
    payload = task["payload"]
    if task_type == "system.echo":
        return {
            "task_type": "system.echo",
            "message": payload["message"],
        }, []
    if task_type == "public_web.search":
        result = search_public_sources(payload["query"], payload["limit"])
        return result, result.pop("_provenance", [])
    if task_type == "public_web.fetch":
        result = fetch_public_pages(payload["urls"])
        return result, result.pop("_provenance", [])
    raise ContractError("No handler is enabled for this task type")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-file", required=True)
    parser.add_argument("--result-file", required=True)
    parser.add_argument("--expected-task-id", required=True)
    args = parser.parse_args()

    started_at = datetime.now(timezone.utc)
    worker_id = f"ossin-public-{os.environ.get('GITHUB_RUN_ID', uuid4().hex)}"
    task_id = args.expected_task_id
    try:
        raw = Path(args.task_file).read_bytes()
        if len(raw) > MAX_TASK_JSON_BYTES:
            raise ContractError("Task input exceeds 16 KiB")
        data = json.loads(raw)
        task = validate_task(data, args.expected_task_id)
        task_id = task["task_id"]
        output, provenance = execute(task)
        result = make_result(
            task_id=task_id, status="succeeded", worker_id=worker_id,
            started_at=started_at, output=output, provenance=provenance,
        )
        exit_code = 0
    except Exception as exc:
        result = make_result(
            task_id=task_id, status="failed", worker_id=worker_id,
            started_at=started_at,
            error_summary=f"{type(exc).__name__}: {exc}"[:1000],
        )
        exit_code = 1

    encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_OUTPUT_JSON_BYTES:
        raise SystemExit("Generated result exceeds 64 KiB")
    Path(args.result_file).write_bytes(encoded + b"\n")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
