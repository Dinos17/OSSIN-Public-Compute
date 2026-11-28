# OSSIN Public Control Plane Architecture

Status: architecture proposal; design only. No runtime behavior is changed by this document.

## Decision

`Dinos17/OSSIN-Public-Compute` is the central OSSIN scheduler and public task control plane.

`Dinos17/OSSIN` is the private security gateway and private compute worker. It owns user authentication, private inputs, private evidence, private task payloads, and the mapping between private task IDs and public opaque work IDs. It is not a second scheduler.

The ThinkPad is a private compute worker attached through the private gateway. It is not a controller.

The public repository is the system's center for task scheduling, worker coordination, public-safe task state, and workload balancing. "Public is central" does not mean private information is copied into a public repository.

## Roles

### Public control plane — OSSIN-Public-Compute

- Owns the canonical public-safe task queue, task leases, worker registry, scheduling decisions, and public-safe task status.
- Runs the scheduler on demand; no scheduled or always-on paid service is assumed.
- Dispatches and executes public-safe workloads in its own GitHub Actions environment.
- Publishes only sanitized task envelopes and public-safe results.
- Coordinates worker availability through explicit, bounded registration/heartbeat/lease messages.
- Has no private GitHub token, Netlify secret, user session, private message, private evidence, or private task payload.

### Private gateway and worker — OSSIN

- Authenticates the user and accepts the original request.
- Classifies sensitivity before any task is exposed to public compute.
- Keeps private task content and evidence inside the private boundary.
- Submits only opaque task IDs, coarse capability/resource requirements, and explicitly approved public-safe task envelopes to the public control plane.
- Consumes scheduler assignments and dispatches eligible private work to its own GitHub Actions worker or the ThinkPad runner.
- Validates worker results and maps opaque public work IDs back to private task records.
- Does not make independent scheduling decisions that conflict with the public scheduler.

### ThinkPad worker

- Advertises available capabilities and bounded resource telemetry through the private gateway.
- Executes only explicitly assigned tasks.
- Receives private task payloads only from the private gateway, never from the public repository.
- Returns results to the private gateway for validation and onward reporting.
- Is optional/offline-capable: the scheduler must not hang indefinitely waiting for it.

## Task and data flow

1. User submits a request to the authenticated private dashboard.
2. Private gateway validates the request and separates it into bounded subtasks.
3. It classifies every subtask as public-safe or private.
4. For a public-safe subtask, it submits a minimal sanitized envelope to the public control plane. The complete input, logs, artifacts, and output must all be safe for public disclosure.
5. For a private subtask, it retains the payload privately and registers only an opaque work ID plus non-sensitive scheduling metadata with the public scheduler. No content, source identities, or revealing task descriptions are sent.
6. Public scheduler selects an eligible worker based on capability, availability, resource estimate, priority, and lease state.
7. Public worker executes public-safe tasks directly. For a private worker assignment, the private gateway resolves the opaque work ID and dispatches the private payload to private Actions or the ThinkPad. The public controller never receives that payload.
8. Workers return results to their permitted boundary. Public results are validated by the public controller; private results are validated by the private gateway.
9. The private gateway combines permitted results, preserves provenance, and updates the authenticated dashboard.

The public scheduler is authoritative for assignment and lease state. The private gateway is authoritative for identity, sensitivity, private payloads, and private evidence. These are separate security responsibilities, not competing schedulers.

## Worker selection and balancing

- Public-safe work may run on public compute, private Actions, or the ThinkPad, subject to the scheduler's live capability and resource data.
- Private work must skip public execution and use only private Actions and/or the ThinkPad.
- Public-first is the default preference for eligible public-safe work, not a rule that overrides capacity, health, task sensitivity, or deadlines.
- Balance independent subtasks across available workers; do not send the same subtask to multiple workers as a normal balancing strategy.
- Use leases with expiry, unique attempt IDs, bounded retries, and confirmed terminal states to prevent duplicate execution.
- Worker availability and resource telemetry must be treated as untrusted hints, bounded and periodically refreshed.
- If the laptop is offline, work must continue on eligible cloud workers or remain queued with an explicit status. Never wait forever.
- All operation must remain on-demand and within the strict $0 constraint. Do not silently introduce paid APIs, paid compute, always-on services, or scheduled workloads.

## Model execution: what "shared across three machines" means

The initial viable design is task-level parallel inference: each eligible worker runs a compatible local copy of the same selected model/runtime and processes separate bounded subtasks. The public scheduler distributes those subtasks and the private gateway combines the results.

This is not model-weight sharding. Splitting a model's weight files across repositories does not create one distributed model. True tensor/pipeline-parallel inference across GitHub-hosted ephemeral runners and a home laptop would require persistent low-latency connectivity, coordinated long-lived processes, compatible runtimes, and a secure network path. The current GitHub Actions architecture does not provide those conditions. Do not implement weight sharding unless a separate feasibility test proves a practical, secure, zero-cost transport and runtime.

Model weights must not be committed into Git repositories merely to distribute them. Each worker should obtain an approved model artifact through a verified, license-compatible source or a separately approved artifact distribution mechanism. No model download or inference may trigger paid usage.

## Protocol requirements

Use a versioned, strict JSON protocol shared by all workers. At minimum:

- `protocol_version`
- opaque `work_id` and unique `attempt_id`
- `task_type` and allowlisted `required_capabilities`
- `data_classification` (`public` or `private`); public workers reject anything except `public`
- bounded `resource_request` and `timeout_seconds`
- `created_at`, `lease_expires_at`, and idempotency key
- explicit payload schema per task type
- result status, worker identity, execution environment, timestamps, output limits, and provenance

The protocol must reject unknown fields, unsupported versions, mismatched IDs, expired leases, oversized inputs/outputs, arbitrary code, and unapproved task types. Private payloads are never serialized into the public protocol.

## GitHub Actions and connectivity constraints

- GitHub Actions runners are ephemeral jobs, not persistent cluster nodes.
- Public workflows must not receive private credentials to dispatch private workflows.
- The private gateway must initiate authenticated actions inside the private boundary; public workflows cannot be given a private token for convenience.
- No inbound port forwarding is required or permitted.
- Any worker communication must use authenticated, outbound HTTPS or the existing GitHub Actions dispatch/artifact mechanisms.
- GitHub-hosted Actions quotas and availability are finite; "free" does not mean unlimited. Scheduling must respect actual account limits and stop rather than incur charges.

## Current implementation gaps

- Public workflow currently supports only `system.echo`, `public_web.search`, and `public_web.fetch`; it is a bounded task worker, not yet a scheduler.
- Existing public contract v1.1 and private contract v1.0 are incompatible and require an explicit migration plan.
- Existing private `task-orchestrator.mts` still owns dispatch and currently sequences public, private Actions, then laptop. It must be reduced to the secure gateway/bridge role after the public scheduler is implemented and tested.
- Existing private chat coordinator still depends on the missing `OPENROUTER_API_KEY`; local model inference is not implemented.
- There is no common worker registration, heartbeat, resource telemetry, lease/claim protocol, or cross-worker result aggregation.
- Public worker dispatch and artifact retrieval have been integrated into the private orchestrator, but a full dashboard-to-public-to-private/laptop end-to-end test has not yet been established.
- No distributed inference or model sharding has been implemented.

## Implementation order

1. Freeze this role split and define the versioned task/lease/result protocol.
2. Implement and test the public scheduler and public-safe queue in the public repository.
3. Implement a narrow private gateway adapter that submits opaque work and consumes assignments without exposing private data.
4. Add private Actions and ThinkPad worker registration/claim/result paths.
5. Add resource-aware task-level scheduling and result aggregation.
6. Benchmark compatible local model copies on each worker under strict $0 constraints.
7. Only then decide whether any deeper model parallelism is technically justified.

No step may weaken the public/private security boundary to simplify orchestration.
