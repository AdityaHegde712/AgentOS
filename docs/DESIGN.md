# AgentOS Unified Design Document

## 1. Overview

AgentOS is a distributed agent execution runtime. It executes multi-step, dynamically planned agent workflows with durable state, idempotent tool execution, bounded retries, quotas, human approval gates, and crash recovery.

### Attribution of Unified Design

- Aditya Hegde - FastAPI Control Plane, Redis rate-limit quotas, Prometheus observability, TTL Lease Reaper, and formal invariant/failure-mode matrix.
- Nitish Kumar - SQS queue with visibility timeouts, heartbeats (`ChangeMessageVisibility`), and DLQ; Stuck-Run Sweeper; LLM Replay (`PLANNED` state); turn-based round-robin scheduling (`W1`–`W8`); code-enforced Policy Check; and the 4-experiment benchmark suite.

### The 5 Core Components & Mental Model

Think of AgentOS like a **hospital**:

1. **Control Plane (FastAPI)** — _The Front Desk_: Accepts `POST /runs`, writes the initial chart, puts a ticket in the queue, and immediately returns `202 Accepted` with a `run_id`.
2. **PostgreSQL ("The Notebook")** — _The Patient Chart_: Stores durable state (`runs`, `steps`, `trajectory`). Workers keep **zero state in RAM**. If a worker dies, another worker reads the chart and continues.
3. **SQS / ElasticMQ** — _The Waiting Line_: Holds lightweight messages `{"run_id": "run42"}`. Manages **visibility timeouts** (hiding a job while a worker holds it) and **Dead-Letter Queues (DLQ)** for poison pills.
4. **Redis** — _The Rate-Limit Gatekeeper_: Fast in-memory token buckets enforcing per-tenant / per-tool quotas (e.g., max 10 payments/sec) without hammering Postgres.
5. **Async Tool Workers + Prometheus** — _The Nurses + Telemetry_: Workers pull one `run_id`, execute **one step**, update the chart, and put the `run_id` back in line if more steps remain. Prometheus scrapes `/metrics` for latency, retries, and active workers.

## 2. System Architecture & Interaction Flow

```mermaid
flowchart LR
    Client["Client / Benchmark"] -->|"1. POST /runs (202)"| API["Control Plane (FastAPI)"]
    API -->|"2. Write QUEUED"| PG[("PostgreSQL")]
    API -->|"3. Enqueue run_id"| SQS["SQS (ElasticMQ / AWS)"]
    Sweeper["Stuck-Run Sweeper"] -.->|"Recover QUEUED > 2m"| SQS
    Worker["Async Worker"] -->|"4. Pull + Heartbeat"| SQS
    Worker -->|"5. Read/Write Steps & Trajectory"| PG
    Worker -->|"6. Check Token Bucket"| Redis[("Redis")]
    Reaper["TTL Lease Reaper"] -.->|"Recover stale IN_PROGRESS"| PG
    API -->|"/metrics"| Prom["Prometheus"]
    Worker -->|"/metrics"| Prom
```

Here's a sample trace **`run42`**: _"Customer asks for a $150 refund on ticket #881."_

### Phase A: Submission (API Thread)

1. Client sends `POST /runs {"agent": "refund_agent", "input": {"ticket_id": 881}}`.
2. FastAPI generates `run_id = "run42"`, inserts a row in `runs` with `status = 'QUEUED'`, and pushes `{"run_id": "run42"}` to SQS.
3. FastAPI returns `202 Accepted {"run_id": "run42", "status": "QUEUED"}`.
   - _Crash edge case_: What if FastAPI crashes _between_ the Postgres `INSERT` and the SQS `send_message`? The **Stuck-Run Sweeper** runs every 60s, finds `QUEUED` runs older than 2 minutes, and re-enqueues them.

### Phase B: Turn 1 — `read_ticket` (Worker A)

1. **W1 Pull**: Worker A calls `sqs.receive_message(WaitTimeSeconds=20)`. SQS hands over `run42` and hides it for `VisibilityTimeout = 30s`. Worker A starts a background async heartbeat task calling `ChangeMessageVisibility` every 10s.
2. **W2 Read Bookmark**: Worker A queries `steps` for `run42`. None exist yet, so `step_no = 1`.
3. **W3 Think (LLM Replay)**: No saved `llm_plan` exists for step 1. Worker A calls the LLM (or simulated LLM), which returns `{"tool": "read_ticket", "args": {"ticket_id": 881}}`. Worker A immediately saves this in `steps` with `status = 'PLANNED'`.
4. **W4 Policy Check**: Code checks rules: `read_ticket` is in `ALLOWED_TOOLS` and has no spend limit → `ALLOW`.
5. **W5 Mark Started**: Worker A updates `steps` (`status = 'IN_PROGRESS'`, `idempotency_key = 'run42-step1'`).
6. **W6 Call Tool**: Worker A checks Redis quota, calls `read_ticket(881, idempotency_key='run42-step1')`, gets `"Customer wants $150 refund"`.
7. **W7 Remember**: Worker A marks step 1 `COMPLETED`, saves `result`, and appends an immutable row to `trajectory`.
8. **W8 Hand Back (Round-Robin)**: The agent isn't done yet. Worker A pushes `{"run_id": "run42"}` to the **back** of SQS and deletes the old SQS message. Worker A is now free for any other run.

### Phase C: Turn 2 — `refund($150)` Hits Human Approval (Worker B)

1. **W1–W3**: Worker B pulls `run42`, reads bookmark (step 1 is `COMPLETED`, so `step_no = 2`), calls LLM → `{"tool": "refund", "args": {"amount": 150}}`, saves `PLANNED`.
2. **W4 Policy Check**: Code rule says `refund > $100` → `NEEDS_APPROVAL`.
3. **Pause without holding a worker**: Worker B sets `runs.status = 'WAITING_APPROVAL'`, deletes the SQS message, and moves on. **Zero workers are blocked** even if the manager takes 6 hours to approve.
4. **Resume**: Manager calls `POST /runs/run42/approve`. FastAPI updates `runs.status = 'QUEUED'` and pushes `{"run_id": "run42"}` back to SQS.

### Phase D: Turn 3 — Crash & Recovery on `refund($150)` (Worker C → Worker D)

1. Worker C pulls `run42`, sees step 2 already has `llm_plan` saved (`PLANNED`), **skips the LLM call (LLM Replay!)**, passes policy (now approved), sets `IN_PROGRESS`, and calls `payments_api.refund(150, idempotency_key="run42-step2")`.
2. **CRASH!** The payment succeeds, but Worker C dies (`SIGKILL`) _before_ writing `COMPLETED` to Postgres.
3. Worker C's heartbeats stop. After 30s, SQS `VisibilityTimeout` expires and `run42` reappears.
4. Worker D pulls `run42`, sees step 2 is `IN_PROGRESS` with key `run42-step2`, and retries `payments_api.refund(150, idempotency_key="run42-step2")`.
5. The Payments API sees `run42-step2` in its own processed-keys table, **does not charge/refund twice**, and returns the original receipt `R-981`.
6. Worker D marks step 2 `COMPLETED`, appends to `trajectory`, and hands back for `send_email` (Step 3) → `COMPLETED`.

## 3. Low-Level Design (LLD)

### A. PostgreSQL Schema & State Machine

```sql
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY,
    agent_name TEXT NOT NULL,
    input_payload JSONB NOT NULL,
    status TEXT NOT NULL, -- QUEUED | RUNNING | WAITING_APPROVAL | COMPLETED | FAILED
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE steps (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    step_no INT NOT NULL,
    idempotency_key TEXT UNIQUE NOT NULL, -- "{run_id}-step{step_no}"
    action TEXT,
    llm_plan JSONB,                       -- Saved before policy/tool call for LLM Replay
    result JSONB,
    status TEXT NOT NULL,                 -- PLANNED | IN_PROGRESS | COMPLETED | FAILED
    attempt_count INT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, step_no)
);

CREATE TABLE trajectory (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    step_no INT NOT NULL,
    event_type TEXT NOT NULL,             -- LLM_PLAN | POLICY | TOOL_CALL | RETRY | APPROVAL
    payload JSONB NOT NULL,
    latency_ms INT,
    cost_usd NUMERIC(10, 6),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

**Valid Run State Transitions** (enforced in `state_machine.py`):

- `QUEUED` → `RUNNING` | `FAILED`
- `RUNNING` → `WAITING_APPROVAL` | `QUEUED` (hand-back) | `COMPLETED` | `FAILED`
- `WAITING_APPROVAL` → `QUEUED` (approved) | `FAILED` (rejected/cancelled)

### B. Pluggable Tool Contract (`Tool` Interface)

AgentOS is a **generic runtime**; applications plug in tools via a clean Python protocol:

```python
class Tool(Protocol):
    name: str
    is_side_effect: bool

    async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]: ...
```

Reference scenarios built on this contract:

1. **Sandboxed Filesystem Agent (`file_agent`, implemented in v1)**: `search_files` (safe), `read_file` (safe), `edit_file` (side-effect, sandbox boundary check + idempotency key). Verified live end-to-end in [E2E_VERIFICATION_REPORT.md](E2E_VERIFICATION_REPORT.md).
2. **Mixed Light/Heavy Agent (`mixed_workload_agent`)**: 2-step vs. 30-step synthetic tasks for `p50`/`p95` scheduling benchmarks.
3. **Refund Agent** *(conceptual walkthrough example above; deferred until task-specific benchmark tools are needed)*.

### C. Dual-Layer Recovery: Sweeper vs. Reaper

| Mechanism                             | What Failure It Catches                                                    | How It Works                                                                                                                          |
| :------------------------------------ | :------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------ |
| **Stuck-Run Sweeper**                 | API crashes _after_ writing `QUEUED` to Postgres, _before_ pushing to SQS. | Every 60s, queries `runs WHERE status='QUEUED' AND updated_at < now() - interval '2 minutes'` and pushes `run_id` to SQS.             |
| **SQS Visibility + TTL Lease Reaper** | Worker crashes _after_ pulling from SQS and marking a step `IN_PROGRESS`.  | SQS re-delivers the message after `VisibilityTimeout` expires; the Reaper also flags steps stuck in `IN_PROGRESS` past max lease TTL. |

### D. Redis Token-Bucket Rate Limiter

Before `W6` executes a tool, a Redis Lua script checks and decrements tokens for `quota:{tenant_id}:{tool_name}`. If empty, the worker either backs off briefly or re-enqueues the run with a short SQS `DelaySeconds`, preventing downstream 429 storms.

## 4. Core Invariants

- **Idempotency**: Every step carries a deterministic `idempotency_key` (`run_id + step_no`). Workers never execute a tool side effect twice for the same key.
- **Atomic State Transitions**: All state changes (`QUEUED -> RUNNING -> WAITING_APPROVAL -> COMPLETED | FAILED`) occur inside PostgreSQL transactions.
- **Dual-Layer Recovery**:
  - **Stuck-Run Sweeper** recovers API crashes before enqueue (`QUEUED` > 2 minutes).
  - **SQS Visibility Timeout + TTL Lease Reaper** recovers worker crashes after dequeue.

## 5. Design Patterns Used

1. **Finite State Machine (FSM)**: Explicit transition table in `state_machine.py` rejects illegal jumps (e.g., `COMPLETED -> RUNNING`) at the domain layer before hitting Postgres.
2. **Idempotency Key Pattern**: Deterministic key `f"{run_id}-step{step_no}"` guarantees at-most-once side effects under at-least-once queue delivery.
3. **Outbox-Adjacent / Dual-Write Sweeper**: Instead of complex CDC/Debezium or 2PC, we pair Postgres + SQS with a lightweight idempotent Sweeper for `QUEUED` runs.
4. **Lease / Heartbeat Pattern**: Workers hold a time-bounded SQS visibility lease and renew it asynchronously; dead workers automatically lose their lease.
5. **Cooperative Turn-Based Scheduling (Round-Robin)**: Each worker executes 1 step and yields the run back to SQS, preventing long runs from starving short runs.
6. **Strategy / Adapter Pattern**: `LLMAdapter` (deterministic mock vs. real OpenAI/Gemini) and `Tool` registry decouple runtime orchestration from model/tool specifics.
7. **Policy-as-Code Interceptor**: `W4` sits deterministically between `W3 (Think)` and `W6 (Act)` so prompt-injected LLM outputs cannot bypass business rules.

## 6. Failure Modes & Mitigations

| Failure Mode                                | Impact                      | Mitigation                                                                       |
| :------------------------------------------ | :-------------------------- | :------------------------------------------------------------------------------- |
| API crash after DB write, before SQS push   | Run stuck in `QUEUED`       | Stuck-Run Sweeper re-enqueues `QUEUED` runs > 2 minutes.                         |
| Worker crash mid-step                       | Step hangs in `IN_PROGRESS` | SQS visibility timeout expires; next worker retries with same `idempotency_key`. |
| Duplicate queue delivery                    | Double tool execution       | PostgreSQL `UNIQUE(idempotency_key)` blocks duplicate side effects.              |
| Head-of-line blocking (long vs. short runs) | High `p50` latency          | Turn-based round-robin interleaves runs step-by-step.                            |
| Quota burst                                 | Downstream overload         | Redis token-bucket rate limiter rejects or delays excess tool calls.             |

## 7. Non-Goals (v1)

- No custom LLM training or fine-tuning.
- Simulated/mocked external tools for deterministic benchmarking.
- Local Docker Compose simulation (AWS SQS swap is config-only).
