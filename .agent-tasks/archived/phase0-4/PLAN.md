# AgentOS Execution Plan (2-Track Parallel Split)

**Goal**: Build a distributed agent execution runtime with durable state, idempotency, retries, quotas, human approval, trajectory logging, and reproducible failure benchmarks.

**Track Ownership**:
- **Track A (Aditya)**: Python scaffolding, structured logging, fault-injection helpers, State Machine, Turn-Based Scheduler/Workers (`W1`–`W8`), Lease Heartbeat/Reaper, and `Tool` / `LLMAdapter` runtime.
- **Track B (Nitish)**: Docker Compose (Postgres, ElasticMQ, Redis, Prometheus), Prometheus `/metrics` exporter, PostgreSQL schema/repo, FastAPI Control Plane, Stuck-Run Sweeper, Policy Engine, Redis Quotas, Trajectory Logger, and Benchmark Suite.

---

## Phase 0: Shared Observability & Benchmark Groundwork
- **Track A (Aditya)**:
  - `pyproject.toml`, `.env.example`, `ruff` & `pytest` config.
  - `src/agentos/observability/logging.py` (structured JSON logger with `run_id`, `step_no`, `worker_id`, `trace_id`).
  - `src/agentos/testing/fault_injection.py` (random failure, outage, lost-reply, worker crash).
- **Track B (Nitish)**:
  - `docker-compose.yml` + `elasticmq.conf` (PostgreSQL 16, ElasticMQ SQS + DLQ, Redis 7, Prometheus).
  - `src/agentos/observability/metrics.py` (Prometheus `/metrics` exporter: step duration, retries, active workers, duplicate side effects).
  - `docs/BENCHMARK_TEMPLATE.md` (standard report format).
- **Exit Criteria**:
  - `docker compose up -d` starts Postgres, ElasticMQ, Redis, and Prometheus cleanly.
  - Sample service emits structured JSON logs and Prometheus scrapes `/metrics`.
  - `pytest` passes smoke tests.

## Phase 1: Walking Skeleton, Control Plane & State Machine
- **Track A (Aditya)**:
  - `src/agentos/core/state_machine.py` (`QUEUED`, `RUNNING`, `WAITING_APPROVAL`, `COMPLETED`, `FAILED` transition guard).
  - `src/agentos/core/interfaces.py` (`Tool` and `LLMAdapter` protocols).
  - `src/agentos/workers/runner.py` (minimal walking skeleton: pull `run_id` from SQS, run 1 mocked tool with `idempotency_key`, mark `COMPLETED`).
- **Track B (Nitish)**:
  - `src/agentos/db/schema.sql` and `src/agentos/db/repository.py` (`runs`, `steps`, `trajectory` tables + async `psycopg` pool).
  - `src/agentos/api/main.py` (`POST /runs` → `202 Accepted`, `GET /runs/{run_id}`, `POST /runs/{run_id}/cancel`).
  - `src/agentos/workers/sweeper.py` (Stuck-Run Sweeper: re-enqueues `QUEUED` runs > 2 minutes).
- **Exit Criteria**:
  - Walking skeleton executes 1 mocked tool end-to-end and survives a mid-step worker kill.
  - Unit tests verify invalid state transitions are rejected.

## Phase 2: Turn-Based Workers, Idempotency, Policy, Retries & Quotas
- **Track A (Aditya)**:
  - Full `W1`–`W8` turn loop in `src/agentos/workers/runner.py` (round-robin hand-back to SQS, LLM Replay from `llm_plan`).
  - Bounded retries with exponential backoff + jitter and deterministic `idempotency_key = f"{run_id}-step{step_no}"`.
  - Reference tools & scenarios (`RefundAgent` tools: `read_ticket`, `refund`, `send_email`; `MixedWorkloadAgent`).
- **Track B (Nitish)**:
  - `src/agentos/core/policy.py` (`ALLOW`, `BLOCK`, `NEEDS_APPROVAL` rules enforced in code).
  - `src/agentos/core/quotas.py` (Redis Lua token-bucket rate limiter per `tenant_id:tool_name`).
  - `src/agentos/db/trajectory.py` (append-only `trajectory` writer for `LLM_PLAN`, `POLICY`, `TOOL_CALL`, `RETRY`).
- **Exit Criteria**:
  - Duplicate step delivery executes side effects exactamente once.
  - Policy engine blocks disallowed tools and routes `refund > $100` to `WAITING_APPROVAL`.
  - Redis quota exhaustion delays or rejects excess requests.

## Phase 3: Human Approval, Trajectory Logging & Lease Recovery
- **Track A (Aditya)**:
  - Async SQS `ChangeMessageVisibility` heartbeat loop in `runner.py`.
  - `src/agentos/workers/reaper.py` (TTL Lease Reaper flagging stale `IN_PROGRESS` steps).
- **Track B (Nitish)**:
  - `POST /runs/{run_id}/approve` and `POST /runs/{run_id}/reject` in `src/agentos/api/main.py`.
  - `GET /runs/{run_id}/trajectory` endpoint and approval event logging.
- **Exit Criteria**:
  - Run pauses at `WAITING_APPROVAL` with zero blocked workers and resumes on approval.
  - Killing a worker mid-step triggers visibility expiry and automatic recovery without duplicate side effects.

## Phase 4: Failure Injection, Benchmarks & Deliverables
- **Track A (Aditya)**:
  - Crash-recovery and scheduling workload generators (light vs. heavy runs, worker `SIGKILL` harness).
- **Track B (Nitish)**:
  - `benchmarks/run_suite.py` running the 4 core experiments (Retry, Idempotency, LLM Replay, FIFO vs. Round-Robin) + Quota Burst & Lease Tuning across 3 failure models (`random_20pct`, `outage_10s`, `lost_reply`).
  - Populate `docs/BENCHMARK_REPORT.md` and `README.md` reproduction steps.
- **Exit Criteria**:
  - Automated benchmark suite generates a reproducible comparison table (`p50`, `p95`, completion rate, cost, duplicate rate).
  - All unit, integration, and end-to-end tests pass.
