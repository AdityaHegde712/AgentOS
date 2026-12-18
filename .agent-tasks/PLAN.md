# AgentOS Execution Plan

**Goal**: Build a distributed agent execution runtime with durable state, idempotency, retries, quotas, human approval, trajectory logging, and reproducible failure benchmarks.

## Phase 0: Shared Observability & Benchmark Groundwork
- **Scope**:
  - Repository scaffolding (`pyproject.toml`, `ruff`, `pytest`, `.env.example`).
  - Docker Compose stack (PostgreSQL, LocalStack SQS, Redis, Prometheus).
  - Structured JSON logging helper with trace/run IDs.
  - Prometheus metrics exporter (latency histograms, retry counters, active workers).
  - Experiment config loader and failure-injection helpers (crash, outage, lost-reply, timeout).
  - Standard benchmark report template.
- **Exit Criteria**:
  - `docker compose up` starts Postgres, LocalStack SQS, Redis, and Prometheus cleanly.
  - Sample service emits structured logs and scrapes `/metrics` in Prometheus.
  - `pytest` runs and passes a smoke test.

## Phase 1: Walking Skeleton, Control Plane & State Machine
- **Scope**:
  - PostgreSQL schema for `runs`, `steps` (with `PLANNED` LLM replay column), and `state_transitions`.
  - Deterministic state machine (`QUEUED -> RUNNING -> WAITING_APPROVAL -> COMPLETED | FAILED`).
  - FastAPI control plane (`POST /runs` returning `202 Accepted`, `GET /runs/{id}`, `POST /runs/{id}/cancel`).
  - SQS producer/consumer integration and Stuck-Run Sweeper (re-enqueues `QUEUED` runs > 2 min).
- **Exit Criteria**:
  - Walking skeleton executes 1 mocked tool end-to-end with an `idempotency_key` and survives a mid-step worker kill.
  - Unit tests verify invalid state transitions are rejected.

## Phase 2: Turn-Based Workers, Idempotency, Policy, Retries & Quotas
- **Scope**:
  - Turn-based async workers (`W1` pull + heartbeat → `W8` hand back to SQS for round-robin).
  - LLM Replay: reuse saved `PLANNED` response on retry/recovery.
  - Policy engine (`ALLOW`, `BLOCK`, `NEEDS_APPROVAL`) enforced in code before tool execution.
  - Idempotency key (`run_id + step_no`) enforcement in PostgreSQL.
  - Bounded retries with exponential backoff + jitter, plus SQS DLQ (`maxReceiveCount`).
  - Redis-backed per-tenant/per-tool rate-limit quotas.
- **Exit Criteria**:
  - Duplicate step delivery executes the tool side effect exactamente once.
  - Policy engine blocks disallowed tools and routes over-limit actions to `WAITING_APPROVAL`.
  - Quota exhaustion rejects or delays excess requests as configured.

## Phase 3: Human Approval, Trajectory Logging & Lease Recovery
- **Scope**:
  - Human-in-the-loop approval endpoints (`POST /runs/{id}/approve|reject`) that re-enqueue approved runs.
  - Append-only `trajectory` log capturing inputs, LLM outputs, tool responses, policy decisions, retries, and cost.
  - TTL Lease Reaper + SQS visibility heartbeat (`ChangeMessageVisibility`) for long-running steps.
- **Exit Criteria**:
  - Run pauses at `WAITING_APPROVAL` without holding a worker and resumes cleanly on approval.
  - Killing a worker mid-step triggers visibility expiry and automatic recovery without data loss.

## Phase 4: Failure Injection, Benchmarks & Deliverables
- **Scope**:
  - 4 core experiments across 3 failure models (random 20% failure, 10s outage, succeeded-reply-lost):
    1. Retry policy: immediate retry vs. exponential backoff + jitter.
    2. Idempotency: keys on vs. off (duplicate side-effect rate).
    3. Crash recovery: LLM replay on vs. off (cost & completion).
    4. Scheduling: FIFO vs. turn-based round-robin (`p50` and `p95` latency).
  - Additional experiments: Quota burst test and lease-interval tuning.
  - Shortlist deliverables: benchmark report, `README.md` reproduction steps, and demo script.
- **Exit Criteria**:
  - Automated benchmark suite produces a reproducible comparison table.
  - All unit, integration, and end-to-end tests pass.
