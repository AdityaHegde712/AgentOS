# AgentOS Live Benchmark Report

**Pipeline**: SWE-bench-inspired 6-task suite + τ-bench `pass^k` + Temporal/DBOS durability.
**Runtime**: Live PostgreSQL, ElasticMQ SQS, Redis Token Bucket, and `WorkerRunner`.
**LLM Adapter**: `SimulatedLLMAdapter` | **Trials per task (`k`)**: `3`

---

## 1. SWE-bench-Inspired Suite & τ-bench `pass^k`

- **`pass@1`**: `100.0%`
- **`pass^3`** (all trials passed): `100.0%`
- **Latency**: `p50 = 561.91 ms`, `p95 = 576.96 ms`

| Task ID | Trials Passed | pass^k | Median Latency (ms) |
| :--- | :---: | :---: | :---: |
| `fix-off-by-one-slice` | 3/3 | PASS | 565.51 |
| `fix-empty-list-mean` | 3/3 | PASS | 561.69 |
| `fix-clamp-bounds` | 3/3 | PASS | 564.19 |
| `fix-dedupe-preserve-order` | 3/3 | PASS | 569.33 |
| `fix-parse-port-validation` | 3/3 | PASS | 556.56 |
| `fix-retry-cap-bound` | 3/3 | PASS | 562.13 |

## 2. Temporal / DBOS Durability & Recovery Suite

| Experiment | Policy | Status | Key Metric | Latency / Recovery (ms) |
| :--- | :--- | :--- | :--- | :---: |
| `lost_reply_idempotency` | `idempotency=ON` | `COMPLETED` | edits=1, dupes=0 | 556.95 |
| `lost_reply_idempotency` | `idempotency=OFF` | `FAILED` | edits=1, dupes=0 | 426.67 |
| `llm_replay_recovery` | `llm_replay=ON` | `RECOVERED` | llm_calls_on_recovery=0 | 62.46 |
| `lease_reaper_recovery` | `ttl=1s` | `QUEUED` | recovered=True | 57.18 |

## 3. Limitations
- Default run uses `SimulatedLLMAdapter` (deterministic baseline, zero model variance).
- Real-LLM `pass^k` runs require Track B's `OpenAICompatibleLLMAdapter`.
- Task suite is intentionally small (6 standalone Python modules) rather than full SWE-bench-lite Docker repos.

## 4. Reproduce
```bash
docker compose up -d
python -m benchmarks.live_suite --k 3 --md-out docs/LIVE_BENCHMARK_REPORT.md
```
