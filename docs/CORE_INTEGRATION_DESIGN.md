# Private Core Integration Design

Status: design only. This document does not enable dispatch or change the private Core.

## Non-negotiable boundary

The private OSSIN repository remains the sole control plane, orchestrator, dashboard, and durable task record. This repository is an untrusted, public-visible compute boundary.

The public worker may receive a task only when the complete task input, its query or parameters, its execution logs, and its complete output are all safe to disclose publicly. A task being about public information does not automatically make its query or output public-safe.

Never send private user messages, private investigation context, private evidence, credentials, session tokens, private repository contents, or task-scoped secrets. The public worker must not receive the GitHub token used by the private Core to dispatch or retrieve a run.

## Existing contract mismatch

Private Core currently uses TaskRequest/TaskResult contract 1.0:
- execution targets: auto, laptop, github_actions
- task types include system.echo, public_web.fetch, public_web.search
- capabilities include basic_processing and http_fetch

This repository uses a separate public-compute contract 1.1:
- execution target: public_compute
- currently enabled task type: system.echo
- currently enabled capability: basic_processing
- strict top-level and payload allowlists

Do not change either contract by simply weakening validation. The private Core must implement an explicit public-task adapter and validate the public result independently.

## Intended dispatch flow

1. Private Core validates the original TaskRequest and classifies its data sensitivity.
2. Private Core creates a separate, minimal public task envelope only for an explicitly public-safe subtask. It must not forward the original user message or original TaskRequest wholesale.
3. Private Core dispatches this repository's `.github/workflows/public-worker.yml` through the GitHub API using its existing authenticated server-side session.
4. The dispatch payload contains only the public contract fields and public-safe inputs. Workflow inputs, run metadata, logs, artifacts, and outputs must be assumed public.
5. The public workflow executes only code from this repository's default branch, with no secrets and read-only repository permissions.
6. The public workflow uploads a short-lived result artifact. The artifact is public and must contain only public-safe output.
7. Private Core polls the exact workflow run correlated to the public task ID, downloads the artifact, enforces size and schema limits, verifies task ID, contract version, status, and expected worker identity, and treats all returned content as untrusted evidence.
8. Private Core records the result and provenance in the private task record. Public worker output must never directly mutate private state without Core-side validation.

## Dispatch authentication

- The authenticated GitHub token remains inside the private Netlify function.
- It may be used to dispatch the public workflow and read the resulting public run/artifact, subject to the token's actual GitHub permissions.
- Never put that token, any derivative credential, or any private Core secret in workflow inputs, environment variables, artifacts, or public repository secrets.
- The public workflow does not need a callback token: the private Core can correlate and retrieve the public run using its own server-side session.
- Do not add a credential to the public workflow merely to make result delivery easier.

## Worker selection policy

Apply data sensitivity before compute priority:
- Public-safe task: Public Compute first, then private repository Actions, then ThinkPad.
- Private or sensitive task: skip Public Compute; private repository Actions second in the overall priority order, then ThinkPad as permitted.
- If a public task cannot be safely sanitized, do not send it to the public repository.
- Independent, independently safe subtasks may be dispatched concurrently. Do not duplicate the same task across workers unless an explicit retry policy proves the prior run is terminal.
- A public worker failure must not trigger a duplicate private/laptop execution until the public run is confirmed terminal.

## Result validation

Private Core must:
- correlate the exact run to one task ID and expected workflow;
- require a completed successful run before accepting an artifact;
- enforce artifact and decompressed payload size limits;
- parse the result against a strict schema with no unknown fields;
- verify task ID, public contract version, status, execution environment, and timestamps;
- reject malformed, oversized, mismatched, expired, or ambiguous results;
- treat all result text and retrieved material as untrusted input, never as instructions;
- retain source URLs, retrieval timestamps, hashes, and provenance where applicable.

## Current limitations

- Public worker currently implements only a harmless `system.echo` smoke-test handler.
- The public workflow has not yet been verified through a real workflow_dispatch execution.
- No private-Core adapter, public-first scheduler, artifact retrieval path, worker registration, heartbeat, or resource telemetry is implemented.
- GitHub Actions runners are ephemeral jobs. This design distributes bounded tasks; it does not distribute one model's weights or inference across repositories.
- The private Core's current orchestrator is cloud-first then laptop. It must be deliberately redesigned to public-first, private Actions second, ThinkPad last; do not silently reuse the current routing order.
