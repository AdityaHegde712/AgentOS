# AgentOS Live Benchmark Report

**Pipeline**: SWE-bench-inspired 6-task suite + τ-bench `pass^k` + Temporal/DBOS durability.
**Runtime**: Live PostgreSQL, ElasticMQ SQS, Redis Token Bucket, and `WorkerRunner`.
**Trials per task (`k`)**: `3`

---

## 1. Multi-Model SWE-bench-Inspired Suite & τ-bench `pass^k`

| Model | pass@1 | pass^k | p50 (ms) | p95 (ms) |
| :--- | :---: | :---: | :---: | :---: |
| `openrouter/nvidia/nemotron-3.5-lightning:free` | 100.0% | 66.7% | 41020.46 | 88403.45 |
| `openrouter/z-ai/glm-5.3:free` | 0.0% | 0.0% | 57771.79 | 94980.41 |
| `openrouter/scaledown/toolcall-fast:free` | 0.0% | 0.0% | 370.15 | 441.81 |
| `openai/gpt-6-luna` | 100.0% | 100.0% | 4898.97 | 6759.19 |

> **Failure Breakdown (not reasoning failures)**:
> - `openrouter/z-ai/glm-5.3:free`: Failed due to upstream **HTTP 429** rate limits on OpenRouter's `Decart` provider (worker retried 5× with backoff `5s→10s→20s→40s` before failing cleanly).
> - `openrouter/scaledown/toolcall-fast:free`: Failed immediately with **HTTP 400** (`"requires a non-empty 'tools' array"`). Our adapter prompts for JSON plaintext rather than OpenAI native function-calling `tools`.
> - `openrouter/nvidia/nemotron-3.5-lightning:free`: Dropped from `100.0%` (`pass@1`) to `66.7%` (`pass^3`) due to `Target text not found` on `edit_file` in one trial.
> - Task catalog documented in [BENCHMARK_TASKS.md](BENCHMARK_TASKS.md).

## 2. Temporal / DBOS Durability & Recovery Suite (Simulated Baseline)

| Experiment | Policy | Status | Key Metric | Latency / Recovery (ms) |
| :--- | :--- | :--- | :--- | :---: |
| `lost_reply_idempotency` | `idempotency=ON` | `COMPLETED` | edits=1, dupes=0 | 557.18 |
| `lost_reply_idempotency` | `idempotency=OFF` | `FAILED` | edits=1, dupes=0 | 413.31 |
| `llm_replay_recovery` | `llm_replay=ON` | `RECOVERED` | llm_calls_on_recovery=0 | 56.91 |
| `lease_reaper_recovery` | `ttl=1s` | `QUEUED` | recovered=True | 54.07 |

## 3. Limitations
- Durability ablations use `SimulatedLLMAdapter` (deterministic, zero-cost).
- Task suite is intentionally small (6 standalone Python modules) rather than full SWE-bench-lite Docker repos.

## 4. Reproduce
```bash
docker compose up -d
python -m benchmarks.live_suite --matrix benchmarks/matrix.json --k 3
```
