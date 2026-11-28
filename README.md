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

This repository, workflow inputs, logs, artifacts, and outputs are public. Treat all of them as visible to anyone. Search queries and URLs submitted to this worker are therefore public disclosures.

The worker must never receive private user messages, private investigation evidence, credentials, API keys, session tokens, or private repository contents. It must not use private Core credentials, execute arbitrary task-supplied code, or accept unbounded work. All returned data is untrusted until validated by the private Core.

## Enabled task types

- `system.echo`: harmless protocol smoke test; requires only `basic_processing`.
- `public_web.search`: searches Wikipedia and GOV.UK public search interfaces; requires `http_fetch`.
- `public_web.fetch`: retrieves 1–3 pages from the explicit `en.wikipedia.org` and `www.gov.uk` allowlist; requires `http_fetch`.

The public web handlers use Python's standard library only. They reject non-HTTPS URLs, unapproved hosts, credentials, non-standard ports, non-public DNS results, redirects, unsupported content types, and responses over 512 KiB. Search/fetch results include collection timestamps and SHA-256 provenance. The worker does not accept arbitrary URLs or arbitrary code.

## Limits

- Contract version: 1.1.
- Input cap: 16 KiB.
- Output cap: 64 KiB.
- Maximum task timeout in contract: 300 seconds.
- Maximum search query: 300 characters; 1–10 results per provider.
- Maximum fetch: 3 URLs; 512 KiB per response; 12,000 extracted text characters per page.
- Artifact retention: 1 day.
- On-demand workflow dispatch only; no schedules or persistent workers.

## Current integration status

The public workflow has been manually smoke-tested successfully. The private OSSIN Core is not yet connected to this worker. Dispatch, result retrieval, sensitivity classification, worker registration, heartbeat, resource telemetry, and distributed inference are not implemented here.

## Operating constraints

- $0-only operation; no paid services or compute.
- No port forwarding.
- No duplicate orchestrator or task database.
- Public tasks only; private tasks remain in the private Core.
