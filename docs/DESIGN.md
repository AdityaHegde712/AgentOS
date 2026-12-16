# AgentOS Design Document

## 1. Overview
AgentOS is a distributed agent execution runtime. It executes multi-step agent workflows with durable state, idempotent tool execution, bounded retries, quotas, human approval gates, and crash recovery.

## 2. System Architecture & Interaction Flow

```mermaid
flowchart LR
    Client["Client / Benchmark"] -->|"POST /runs"| API["Control Plane (FastAPI)"]
    API -->|"Persist state & idempotency"| PG[("PostgreSQL")]
    API -->|"Dispatch step + lease"| Redis[("Redis Queue")]
    Worker["Tool Workers (Async)"] -->|"Pop step & renew lease"| Redis
    Worker -->|"Check/commit idempotency & trajectory"| PG
    API -->|"/metrics"| Prom["Prometheus"]
    Worker -->|"/metrics"| Prom
```

### Primary Execution Loop
1. **Submit**: Client sends `POST /runs` to Control Plane.
2. **Persist**: Control Plane writes `runs` and initial `steps` to PostgreSQL in `PENDING` state.
3. **Schedule**: Scheduler moves ready steps to `RUNNING` and pushes step IDs to Redis with a lease TTL.
4. **Execute**: Tool Worker pops a step, checks the PostgreSQL idempotency key, executes the tool, and records the trajectory event.
5. **Complete / Retry**: Worker commits the result to PostgreSQL. On failure or timeout, Scheduler applies the retry policy or marks the step `FAILED`.

## 3. Core Invariants
- **Idempotency**: Every step carries a unique `idempotency_key`. Workers must never execute a tool side effect twice for the same key.
- **Atomic State Transitions**: All state changes (`PENDING -> RUNNING -> WAITING_APPROVAL -> COMPLETED | FAILED`) occur inside PostgreSQL transactions.
- **Lease-Based Recovery**: A background reaper scans for expired Redis leases and reschedules orphaned steps.

## 4. Failure Modes & Mitigations
| Failure Mode | Impact | Mitigation |
| :--- | :--- | :--- |
| Worker crash mid-step | Step hangs in `RUNNING` | Redis lease expires; reaper reschedules step; idempotency key prevents duplicate side effects. |
| Duplicate queue delivery | Double tool execution | PostgreSQL `UNIQUE(idempotency_key)` constraint blocks duplicate execution. |
| Slow/hanging tool | Worker pool exhaustion | Per-step execution timeout cancels task and triggers retry policy. |
| Quota burst | Downstream overload | Redis token-bucket rate limiter rejects or delays excess tool calls. |

## 5. Non-Goals (v1)
- No custom LLM training or fine-tuning.
- No multi-region cloud deployment (local Docker Compose simulation only).
- Simulated/mocked external tools for deterministic benchmarking.
