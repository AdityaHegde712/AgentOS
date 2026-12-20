# Nitish / Claude Execution Spec (Track B)

Read `docs/DESIGN.md` and `.agent-tasks/DECISIONS.md` first. You own **Track B** of AgentOS. Execute strictly in order by phase.

## Mandatory Rules
1. **Git Workflow (Full Mode)**:
   - NEVER commit directly to `main` or `dev`.
   - Always branch off `dev`: `git checkout dev && git pull && git checkout -b feat/<short-name>`.
   - Rebase onto `dev` before opening a PR to `dev`. Use conventional commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`).
   - NEVER merge your own PRs; leave PRs targeting `dev` for review.
2. **Code & Safety**:
   - Python 3.12+, `asyncio`, Pydantic v2, `psycopg` (v3 async), `boto3`, `redis.asyncio`, `prometheus-client`.
   - UTF-8 encoding, LF line endings. Never read or edit `.env` (use `.env.example`).
   - Never weaken or delete existing test assertions.
   - Do not modify files owned by Track A (`src/agentos/core/state_machine.py`, `src/agentos/workers/runner.py`, `src/agentos/workers/reaper.py`, `src/agentos/observability/logging.py`, `src/agentos/testing/fault_injection.py`) unless explicitly coordinated.

---

## Phase 0 (Track B): Infrastructure, Metrics & Report Template
**Branch**: `feat/phase0-infra-metrics` (branched from `dev`)

1. **Create `docker-compose.yml`** at repo root with 4 services:
   - `postgres`: `postgres:16-alpine`, port `5432`, user `agentos`, password `agentos`, db `agentos`, healthcheck `pg_isready -U agentos`.
   - `elasticmq`: `softwaremill/elasticmq-native:latest`, ports `9324:9324` (SQS) and `9325:9325` (UI), mounting `./infra/elasticmq.conf`.
   - `redis`: `redis:7-alpine`, port `6379`, healthcheck `redis-cli ping`.
   - `prometheus`: `prom/prometheus:latest`, port `9090`, mounting `./infra/prometheus.yml`.
2. **Create `infra/elasticmq.conf`**:
   - Define queue `agentos-runs` with `defaultVisibilityTimeout = 30 seconds`, `deadLettersQueue { name = "agentos-runs-dlq", maxReceiveCount = 3 }`, and queue `agentos-runs-dlq`.
3. **Create `infra/prometheus.yml`**:
   - Scrape `host.docker.internal:8000` (API) and `host.docker.internal:8001` (Worker) every `5s` on `/metrics`.
4. **Create `src/agentos/observability/metrics.py`**:
   - Export Prometheus metrics using `prometheus_client`:
     - `STEP_DURATION_SECONDS = Histogram("agentos_step_duration_seconds", "Step execution duration", ["tool", "status"])`
     - `STEP_RETRIES_TOTAL = Counter("agentos_step_retries_total", "Total step retries", ["tool", "reason"])`
     - `ACTIVE_WORKERS = Gauge("agentos_active_workers", "Active worker tasks")`
     - `DUPLICATE_SIDE_EFFECTS_TOTAL = Counter("agentos_duplicate_side_effects_total", "Detected duplicate side effects", ["tool"])`
   - Provide `start_metrics_server(port: int)` or FastAPI `/metrics` ASGI mount helper.
5. **Create `docs/BENCHMARK_TEMPLATE.md`**:
   - Markdown table template with columns: `Experiment | Policy | Failure Model | Completion Rate | p50 (ms) | p95 (ms) | Duplicate Side Effects | Avg Cost (USD)`.
6. **Verify**:
   - Run `docker compose up -d` and confirm all 4 containers are healthy.
   - Write `tests/unit/test_metrics.py` verifying metric registration and `/metrics` text output.
   - Run `pytest tests/unit/test_metrics.py`.

---

## Phase 1 (Track B): Database Schema, Repository, Control Plane & Sweeper
**Branch**: `feat/phase1-api-db-sweeper` (branched from `dev` after Phase 0 merges)

1. **Create `src/agentos/db/schema.sql`**:
   - Implement exact `runs`, `steps`, and `trajectory` tables from `docs/DESIGN.md` Section 3A.
   - Add index `CREATE INDEX idx_runs_status_updated ON runs(status, updated_at);`.
2. **Create `src/agentos/db/repository.py`**:
   - Async `psycopg_pool.AsyncConnectionPool` wrapper.
   - Methods:
     - `create_run(run_id, agent_name, input_payload) -> dict`
     - `get_run(run_id) -> dict | None` (includes ordered `steps`)
     - `update_run_status(run_id, expected_from, new_status) -> bool` (atomic `WHERE status = %s` check)
     - `get_steps(run_id) -> list[dict]`
     - `upsert_step_plan(run_id, step_no, action, llm_plan) -> None`
     - `mark_step_in_progress(run_id, step_no, idempotency_key) -> None`
     - `mark_step_completed(run_id, step_no, result) -> None`
     - `find_stuck_queued_runs(older_than_seconds: int = 120) -> list[str]`
3. **Create `src/agentos/api/main.py`** (FastAPI):
   - `POST /runs`: Accepts `{"agent": str, "input": dict}`, generates `run_id`, calls `create_run` (`QUEUED`), pushes `{"run_id": run_id}` to ElasticMQ SQS via `boto3`, returns `202 Accepted` with `{"run_id": run_id, "status": "QUEUED"}`.
   - `GET /runs/{run_id}`: Returns `404` if missing, else run status + steps.
   - `POST /runs/{run_id}/cancel`: Transitions run to `FAILED` (`409 Conflict` if already terminal).
   - Mount Prometheus `/metrics`.
4. **Create `src/agentos/workers/sweeper.py`**:
   - Async loop running every `60s`: calls `find_stuck_queued_runs(120)` and re-enqueues each `run_id` to SQS.
5. **Verify**:
   - Integration tests in `tests/integration/test_api_db.py`: test `POST /runs` returns `202`, `GET /runs/{id}` returns `QUEUED`, and sweeper re-enqueues stale `QUEUED` rows.

---

## Phase 2 (Track B): Policy Engine, Redis Quotas & Trajectory Writer
**Branch**: `feat/phase2-policy-quotas-trajectory` (branched from `dev`)

1. **Create `src/agentos/core/policy.py`**:
   - Define `PolicyDecision(Enum): ALLOW | BLOCK | NEEDS_APPROVAL`.
   - Implement `evaluate_policy(tool_name: str, args: dict, run_cost_usd: float) -> PolicyResult`:
     - Block tools not in `ALLOWED_TOOLS` (e.g., `delete_customer` -> `BLOCK`).
     - If `tool_name == "refund"` and `args.get("amount", 0) > 100` -> `NEEDS_APPROVAL`.
     - If `run_cost_usd >= max_cost_usd` -> `BLOCK`.
     - Otherwise -> `ALLOW`.
2. **Create `src/agentos/core/quotas.py`**:
   - Implement `RedisTokenBucket` using an atomic Redis Lua script on key `quota:{tenant_id}:{tool_name}`.
   - Method `async def acquire(tenant_id: str, tool_name: str, tokens: int = 1) -> tuple[bool, float]` returning `(allowed, retry_after_seconds)`.
3. **Create `src/agentos/db/trajectory.py`**:
   - `async def append_trajectory(run_id: str, step_no: int, event_type: str, payload: dict, latency_ms: int | None = None, cost_usd: float | None = None) -> None`.
4. **Verify**:
   - Unit tests for all policy branches (`ALLOW`, `BLOCK`, `NEEDS_APPROVAL`) and Lua token bucket refill/exhaustion.

---

## Phase 3 (Track B): Human Approval Endpoints & Trajectory API
**Branch**: `feat/phase3-approval-endpoints` (branched from `dev`)

1. **Update `src/agentos/api/main.py`**:
   - `POST /runs/{run_id}/approve`: Validates run is in `WAITING_APPROVAL`, transitions to `QUEUED`, logs `APPROVAL` event to `trajectory`, and pushes `{"run_id": run_id}` to SQS.
   - `POST /runs/{run_id}/reject`: Validates run is in `WAITING_APPROVAL`, transitions to `FAILED`, logs `APPROVAL` rejection event.
   - `GET /runs/{run_id}/trajectory`: Returns ordered list of `trajectory` rows for `run_id`.
2. **Verify**:
   - Integration test: run in `WAITING_APPROVAL` -> `POST /approve` -> transitions to `QUEUED` and appears in SQS.

---

## Phase 4 (Track B): Benchmark Runner & Deliverables
**Branch**: `feat/phase4-benchmarks` (branched from `dev`)

1. **Create `benchmarks/run_suite.py`**:
   - Runs 4 core experiments using Track A's fault injectors and workload generators across 3 failure models (`random_20pct`, `outage_10s`, `lost_reply`):
     1. Immediate retry vs. exponential backoff + jitter.
     2. Idempotency keys ON vs. OFF.
     3. LLM replay ON vs. OFF.
     4. FIFO vs. turn-based round-robin (`p50` and `p95`).
   - Also runs Quota Burst and Lease-Interval Tuning experiments.
   - Outputs `docs/BENCHMARK_REPORT.md` using `docs/BENCHMARK_TEMPLATE.md`.
2. **Update `README.md`**:
   - Clean installation, `docker compose up -d`, `pytest`, and benchmark reproduction commands.
