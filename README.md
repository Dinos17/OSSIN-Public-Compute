# OSSIN Public Compute

The public compute worker for [OSSIN](https://github.com/Dinos17/OSSIN).

## Purpose

This repository will host OSSIN's first-priority, GitHub-hosted compute worker. It is a separate, deliberately limited execution environment—not a second OSSIN Core.

## Architecture

- **OSSIN private Core** remains the sole control plane, orchestrator, dashboard, and source of truth.
- **Public Compute** is the first compute priority for eligible public-safe tasks.
- **Private repository Actions** is the second compute priority.
- **ThinkPad self-hosted runner** is the third compute priority.

The scheduler must classify data sensitivity before selecting a worker. Priority never overrides the security boundary.

## Public-worker security boundary

This repository and its workflows are public. Treat all workflow inputs, logs, artifacts, and outputs as potentially visible to anyone.

The public worker must:

- Accept only explicitly approved, sanitized, non-sensitive task payloads.
- Never receive private user messages, private investigation evidence, credentials, API keys, session tokens, or private repository contents.
- Never store secrets or use private Core credentials.
- Execute only allowlisted, bounded task handlers; never execute arbitrary task-supplied code or shell commands.
- Treat fetched pages and returned data as untrusted input.
- Return results as untrusted data for validation by the private Core.
- Enforce strict input, output, runtime, and network limits.

Tasks containing private or sensitive data are ineligible for this worker and must remain within trusted execution environments.

## Current status

Repository foundation only. No worker protocol, task dispatcher, or executable workflow is active yet.

## Project constraints

- $0-only operation; no paid services or compute.
- No port forwarding.
- No duplicate orchestrator or task database.
- On-demand execution only unless explicitly changed.
