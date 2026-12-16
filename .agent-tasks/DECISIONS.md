# Architecture Decision Records (ADRs)

## ADR-001: Primary Language & Runtime Stack
- **Status**: Accepted
- **Decision**: Use Python 3.12+ with `asyncio`, FastAPI (control plane API), and Pydantic v2 (schemas).
- **Rationale**: Fast iteration, strong async ecosystem, and direct alignment with AI/agentic tooling.
- **Rejected**: Go or Rust (slower prototyping for agentic schemas).

## ADR-002: State & Queue Backend (PostgreSQL + Redis)
- **Status**: Accepted
- **Decision**: Use PostgreSQL for durable state, idempotency keys, trajectory logs, and approval gates. Use Redis for worker queues, leases, and rate-limit quotas.
- **Rationale**: Industry-standard separation of ACID durability and low-latency coordination.
- **Rejected**:
  - PostgreSQL-only (`SKIP LOCKED`): Lower queue throughput under heavy polling.
  - SQLite + in-memory: Cannot support multi-worker concurrency or realistic crash recovery.

## ADR-003: Local Simulation Environment
- **Status**: Accepted
- **Decision**: Run all services (control plane, workers, Postgres, Redis, Prometheus) via Docker Compose.
- **Rationale**: Reproducible multi-process failure injection and benchmarking on local machines.

## ADR-004: Git Collaboration Workflow
- **Status**: Accepted
- **Decision**: Enforce Git Workflow Full Mode (`main` canonical, `dev` integration, feature branches off `dev`, rebase-onto-dev, PRs to `dev`).
- **Rationale**: Safe 2-person collaboration across separate systems.
