# Architecture Decision Records (ADRs)

## ADR-001: Primary Language & Runtime Stack
- **Status**: Accepted
- **Decision**: Use Python 3.12+ with `asyncio`, FastAPI (control plane API), and Pydantic v2 (schemas).
- **Rationale**: Fast iteration, strong async ecosystem, and direct alignment with AI/agentic tooling.
- **Rejected**: Go or Rust (slower prototyping for agentic schemas).

## ADR-002: State, Queue & Quota Backends (PostgreSQL + SQS + Redis)
- **Status**: Accepted
- **Decision**:
  - **PostgreSQL**: Durable state (`runs`, `steps`), idempotency keys, LLM replay cache, and append-only trajectory logs.
  - **SQS (LocalStack locally, AWS SQS in cloud)**: Job queue with native visibility timeouts, heartbeats (`ChangeMessageVisibility`), and Dead-Letter Queue (`maxReceiveCount`).
  - **Redis**: Low-latency token-bucket rate-limit quotas and worker lease tracking.
- **Rationale**: Isolates queue polling from Postgres MVCC bloat, leverages battle-tested SQS visibility/DLQ semantics, and keeps rate-limiting fast. Building custom visibility timeout and DLQ logic is bug-prone—even with AI agents writing the code—because handling all edge cases ourselves takes focus away from the core agentic runtime premise of the project.
- **Rejected**:
  - PostgreSQL-only (`SKIP LOCKED`): Adds polling latency (50–250ms+) and row-lock contention under high concurrency, and still requires building custom visibility/DLQ logic.
  - DynamoDB: Lacks SQL aggregations for `p50`/`p95` benchmarks, makes trajectory querying awkward, imposes a 100-item transaction limit, and adds LocalStack/DynamoDB Local friction without clear benefit over PostgreSQL.

## ADR-003: Dual-Write & Crash Recovery Mechanisms
- **Status**: Accepted
- **Decision**: Implement both a **Stuck-Run Sweeper** (re-enqueues `QUEUED` runs older than 2 minutes) and a **TTL Lease Reaper** (recovers `RUNNING` steps whose worker crashed).
- **Rationale**: Postgres and SQS are separate systems; the sweeper handles API crashes before enqueue, and the reaper/SQS visibility timeout handles worker crashes after dequeue.

## ADR-004: Turn-Based Round-Robin & LLM Replay
- **Status**: Accepted
- **Decision**: Workers execute one step per turn and re-enqueue unfinished runs (round-robin). Save LLM responses (`PLANNED`) in PostgreSQL before policy checks and tool execution.
- **Rationale**: Prevents head-of-line blocking (`p50`/`p95` fairness) without knowing run length upfront, and eliminates duplicate LLM calls on crash recovery.

## ADR-005: Local Simulation Environment & Git Workflow
- **Status**: Accepted
- **Decision**: Run all services via Docker Compose. Enforce Git Workflow Full Mode (`main` canonical, `dev` integration, feature branches off `dev`).
- **Rationale**: Reproducible multi-process failure injection and safe 2-person collaboration.
