# AgentOS Unified Design Document

## 1. Overview
AgentOS is a distributed agent execution runtime. It executes multi-step, dynamically planned agent workflows with durable state, idempotent tool execution, bounded retries, quotas, human approval gates, and crash recovery.

### Attribution of Unified Design
- **From initial `DESIGN.md`**: FastAPI Control Plane, Redis rate-limit quotas, Prometheus observability, TTL Lease Reaper, and formal invariant/failure-mode matrix.
- **From `nitish-version.md`**: SQS queue with visibility timeouts, heartbeats (`ChangeMessageVisibility`), and DLQ; Stuck-Run Sweeper; LLM Replay (`PLANNED` state); turn-based round-robin scheduling (`W1`–`W8`); code-enforced Policy Check; and the 4-experiment benchmark suite.

## 2. System Architecture & Interaction Flow

```mermaid
flowchart LR
    Client["Client / Benchmark"] -->|"POST /runs (202)"| API["Control Plane (FastAPI)"]
    API -->|"Persist state & trajectory"| PG[("PostgreSQL")]
    API -->|"Enqueue run_id"| SQS["SQS (LocalStack / AWS)"]
    Sweeper["Stuck-Run Sweeper"] -->|"Re-enqueue QUEUED > 2m"| SQS
    Worker["Tool Workers (Async)"] -->|"Pull + Heartbeat"| SQS
    Worker -->|"Check/commit state & idempotency"| PG
    Worker -->|"Check rate-limit quotas"| Redis[("Redis")]
    API -->|"/metrics"| Prom["Prometheus"]
    Worker -->|"/metrics"| Prom
```

### Worker Turn Loop (`W1`–`W8`)
1. **W1 Pull**: Worker pulls `run_id` from SQS and starts `ChangeMessageVisibility` heartbeats.
2. **W2 Read Bookmark**: Worker queries PostgreSQL `steps` for `run_id` to find the latest state.
3. **W3 Think (LLM Replay)**: If a `PLANNED` LLM response exists, reuse it. Otherwise call the LLM once and save it.
4. **W4 Policy Check**: Code rules evaluate `ALLOW`, `BLOCK`, or `NEEDS_APPROVAL` (e.g., refund > $100).
5. **W5 Mark Started**: Write `IN_PROGRESS` to PostgreSQL before calling the tool.
6. **W6 Call Tool**: Execute tool with deterministic `idempotency_key = "{run_id}-step{step_no}"` and Redis quota check.
7. **W7 Remember**: Mark step `COMPLETED` and append to the immutable `trajectory` log.
8. **W8 Hand Back**: If the run is not finished, push `run_id` to the back of SQS (round-robin) and delete the old message.

## 3. Core Invariants
- **Idempotency**: Every step carries a deterministic `idempotency_key` (`run_id + step_no`). Workers never execute a tool side effect twice for the same key.
- **Atomic State Transitions**: All state changes (`QUEUED -> RUNNING -> WAITING_APPROVAL -> COMPLETED | FAILED`) occur inside PostgreSQL transactions.
- **Dual-Layer Recovery**:
  - **Stuck-Run Sweeper** recovers API crashes before enqueue (`QUEUED` > 2 minutes).
  - **SQS Visibility Timeout + TTL Lease Reaper** recovers worker crashes after dequeue.

## 4. Failure Modes & Mitigations
| Failure Mode | Impact | Mitigation |
| :--- | :--- | :--- |
| API crash after DB write, before SQS push | Run stuck in `QUEUED` | Stuck-Run Sweeper re-enqueues `QUEUED` runs > 2 minutes. |
| Worker crash mid-step | Step hangs in `IN_PROGRESS` | SQS visibility timeout expires; next worker retries with same `idempotency_key`. |
| Duplicate queue delivery | Double tool execution | PostgreSQL `UNIQUE(idempotency_key)` blocks duplicate side effects. |
| Head-of-line blocking (long vs. short runs) | High `p50` latency | Turn-based round-robin interleaves runs step-by-step. |
| Quota burst | Downstream overload | Redis token-bucket rate limiter rejects or delays excess tool calls. |

## 5. Non-Goals (v1)
- No custom LLM training or fine-tuning.
- Simulated/mocked external tools for deterministic benchmarking.
- Local Docker Compose simulation (AWS SQS swap is config-only).
