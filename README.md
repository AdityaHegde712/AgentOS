# AgentOS

Distributed agent execution runtime with durable state, idempotent tool execution, bounded retries, quotas, human approval gates, and crash recovery.

See [docs/DESIGN.md](docs/DESIGN.md) for architecture, [docs/E2E_VERIFICATION_REPORT.md](docs/E2E_VERIFICATION_REPORT.md) for live E2E verification, and [`.agent-tasks/PLAN.md`](.agent-tasks/PLAN.md) for the current phase plan.

## Quick Start

Requires Python 3.12+ and Docker.

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
docker compose up -d        # postgres, elasticmq (SQS :9324), redis, prometheus
```

If host port `5432` is taken, set `POSTGRES_PORT=5433` and update `POSTGRES_DSN` in `.env`.

Run the services (each in its own terminal):

```bash
python -m agentos.api.serve         # FastAPI control plane + /metrics (:8000)
python -m agentos.workers.main      # Turn-based worker + /metrics (:8001)
python -m agentos.workers.sweeper   # Stuck-run sweeper
```

## Tests

```bash
python -m pytest                    # runs unit + integration (auto-skips if docker is down)
ruff check .
```

## Benchmark Summary

| Suite | Highlights | Report |
| :--- | :--- | :--- |
| **Live Runtime (`SimulatedLLMAdapter`, `k=3`)** | `pass@1 = 100.0%`, `pass^3 = 100.0%`, `p50 = 561.91 ms`, `p95 = 576.96 ms` | [LIVE_BENCHMARK_REPORT.md](docs/LIVE_BENCHMARK_REPORT.md) |
| **Durability (Lost Reply / Replay / Reaper)** | Idempotency `ON` → `COMPLETED` (`0` dupes) vs `OFF` → `FAILED`; LLM replay `0` calls on recovery (`62.46 ms`); Reaper `57.18 ms` | [LIVE_BENCHMARK_REPORT.md](docs/LIVE_BENCHMARK_REPORT.md) |
| **Virtual-Time Ablations (6 experiments)** | Retry, idempotency, LLM replay, FIFO vs. round-robin, quota burst, lease tuning | [BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md) |
| **Real-LLM Smoke (`openrouter`)** | `nvidia/nemotron-3.5-lightning:free` completed `file_agent` end-to-end in `27.0 s` (`3` HTTP 200 calls, `$0.00`) | [LLM_SMOKE_REPORT.md](docs/LLM_SMOKE_REPORT.md) |

## Reproduce Benchmarks

```bash
# Virtual-time ablation suite
python -m benchmarks.run_suite --seeds 10 --runs 200

# Live-runtime SWE-bench-inspired suite + durability (uses LLM_PROVIDER from env)
python -m benchmarks.live_suite --k 3 --md-out docs/LIVE_BENCHMARK_REPORT.md
```
