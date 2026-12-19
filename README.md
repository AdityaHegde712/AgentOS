# AgentOS

Distributed agent execution runtime with durable state, idempotent tool execution, bounded retries, quotas, human approval gates, and crash recovery.

See [docs/DESIGN.md](docs/DESIGN.md) for architecture and [`.agent-tasks/PLAN.md`](.agent-tasks/PLAN.md) for the phased execution plan.

## Quick start

Requires Python 3.12+ and Docker.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
docker compose up -d        # postgres, elasticmq (SQS), redis, prometheus
```

If host port 5432 is taken, run `POSTGRES_PORT=5433 docker compose up -d` and set
`POSTGRES_DSN=postgresql://agentos:agentos@localhost:5433/agentos`.

Run the services (each in its own terminal):

```bash
uvicorn agentos.api.main:app --port 8000     # control plane + /metrics
python -m agentos.workers.sweeper            # stuck-run sweeper
```

## Tests

```bash
pytest          # integration and Redis tests skip themselves if docker compose is down
ruff check src tests benchmarks
```

## Benchmarks

```bash
python -m benchmarks.run_suite               # writes docs/BENCHMARK_REPORT.md
python -m benchmarks.run_suite --seeds 10 --runs 200
```

Runs six experiments (retry policy, idempotency, LLM replay, FIFO vs round-robin, quota
burst, lease tuning) across the `random_20pct`, `outage_10s` and `lost_reply` failure models.
Results are deterministic per seed. They come from a virtual-time model of the turn loop
(`benchmarks/sim.py`), not the live runner.
