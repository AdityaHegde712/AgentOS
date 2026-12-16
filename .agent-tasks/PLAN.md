# AgentOS Execution Plan

**Goal**: Build a distributed agent execution runtime with durable state, idempotency, retries, quotas, human approval, trajectory logging, and reproducible failure benchmarks.

## Phase 0: Shared Observability & Benchmark Groundwork
- **Scope**:
  - Repository scaffolding (`pyproject.toml`, `ruff`, `pytest`, `.env.example`).
  - Docker Compose stack (PostgreSQL, Redis, Prometheus).
  - Structured JSON logging helper with trace/run IDs.
  - Prometheus metrics exporter (latency histograms, retry counters, active workers).
  - Experiment config loader and failure-injection helpers (crash, timeout, network delay).
  - Standard benchmark report template.
- **Exit Criteria**:
  - `docker compose up` starts Postgres, Redis, and Prometheus cleanly.
  - Sample service emits structured logs and scrapes `/metrics` in Prometheus.
  - `pytest` runs and passes a smoke test.

## Phase 1: Control Plane, Scheduler & State Machine
- **Scope**:
  - PostgreSQL schema for `runs`, `steps`, and `state_transitions`.
  - Deterministic state machine (`PENDING -> RUNNING -> WAITING_APPROVAL -> COMPLETED | FAILED`).
  - FastAPI control plane endpoints (`POST /runs`, `GET /runs/{id}`, `POST /runs/{id}/cancel`).
  - Scheduler dispatching ready steps to Redis queues with lease TTLs.
- **Exit Criteria**:
  - State transitions persist atomically in PostgreSQL.
  - Unit tests verify invalid state transitions are rejected.
  - Integration test submits a run and schedules a step into Redis.

## Phase 2: Tool Workers, Idempotency, Retries & Quotas
- **Scope**:
  - Async Python tool workers consuming Redis queues and renewing leases.
  - Idempotency key enforcement in PostgreSQL (preventing duplicate side effects).
  - Configurable retry policies (exponential backoff, jitter, max attempts) and step timeouts.
  - Redis-backed per-tenant/per-tool rate-limit quotas and basic authorization checks.
- **Exit Criteria**:
  - Duplicate step delivery executes the tool side effect exactamente once.
  - Timeout and retry policies pass unit and integration tests.
  - Quota exhaustion rejects or queues excess requests as configured.

## Phase 3: Human Approval, Trajectory Logging & Recovery
- **Scope**:
  - Human-in-the-loop approval gate (`WAITING_APPROVAL` pause and `POST /runs/{id}/approve|reject`).
  - Append-only trajectory log capturing inputs, outputs, latencies, and errors per step.
  - Crash recovery loop: detect expired Redis leases and reschedule orphaned steps.
- **Exit Criteria**:
  - Run pauses at approval gate and resumes cleanly upon approval.
  - Killing a worker mid-step triggers lease expiry and automatic recovery without data loss.

## Phase 4: Failure Injection, Benchmarks & Deliverables
- **Scope**:
  - Baseline vs. retry/scheduling policy experiments (completion rate, cost, latency, duplicate-side-effect rate).
  - Failure-injection suite (worker crash, Redis/network latency, tool timeout).
  - Shortlist deliverables: benchmark report, `README.md` reproduction steps, and demo script.
- **Exit Criteria**:
  - Automated benchmark suite produces a reproducible comparison table.
  - All unit, integration, and end-to-end tests pass.
