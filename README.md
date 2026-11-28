# OSSIN Public Compute

The public compute worker for [OSSIN](https://github.com/Dinos17/OSSIN).

## Purpose

This repository hosts OSSIN's first-priority GitHub Actions worker. It is a separate, deliberately limited execution environment—not a second OSSIN Core.

## Compute priority

1. Public Compute — first priority for eligible public-safe tasks.
2. Private OSSIN repository Actions — second priority.
3. ThinkPad self-hosted runner — third priority.

The private OSSIN Core remains the only control plane, orchestrator, dashboard, and source of truth. Data sensitivity is checked before worker priority; private tasks must never be sent here.

## Security boundary

This repository, workflow inputs, logs, artifacts, and outputs are public. Treat all of them as visible to anyone.

The worker must never receive private user messages, private investigation evidence, credentials, API keys, session tokens, or private repository contents. It must not use private Core credentials, execute arbitrary task-supplied code, or accept unbounded work. All returned data is untrusted until validated by the private Core.

## Initial implementation

- `.github/workflows/public-worker.yml`: on-demand GitHub Actions workflow; requests read-only repository permission and no secrets.
- `worker/contracts.py`: dependency-free strict task/result contract, version 1.1.
- `worker/runner.py`: bounded runner with an explicit handler allowlist.
- Currently enabled task: `system.echo` only, for protocol smoke testing.
- Input cap: 16 KiB; output cap: 64 KiB; task timeout contract: at most 300 seconds; artifact retention: 1 day.

The public worker is not yet connected to the private Core. No automatic dispatch, worker registration, heartbeat, resource telemetry, or distributed inference is implemented.

## Operating constraints

- $0-only operation; no paid services or compute.
- No port forwarding.
- No duplicate orchestrator or task database.
- On-demand execution only.
