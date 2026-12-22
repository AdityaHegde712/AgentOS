# AgentOS Latency Profiling & Optimization Report

**Branch**: `feat/phase6-latency-optimization`  
**Stack**: PostgreSQL 16, ElasticMQ SQS, Redis 7, `WorkerRunner`, `OpenAICompatibleLLMAdapter`  
**Baseline**: PR #13 (`docs/LIVE_BENCHMARK_REPORT.md`, `benchmarks/results/live_results.json`)  
**After Results**: `benchmarks/results/latency_opt_results.json`

---

## 1. Per-Turn Latency Breakdown (Before Optimization)

Added `TurnTiming` instrumentation in [../src/agentos/workers/runner.py](../src/agentos/workers/runner.py) logging `db_ms`, `llm_ms`, `policy_ms`, `quota_ms`, `tool_ms`, `queue_ms`, and `total_ms` per turn (`fix-off-by-one-slice`, 3 trials each).

| Stage | Simulated (mean / median) | `gpt-6-luna` (mean / median) | Share (Simulated) | Share (`gpt-6-luna`) | Controllable? |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`llm_ms`** | `0.03 / 0.02 ms` | **`1,829.18 / 1,670.79 ms`** | `0.0%` | **`95.2%`** | Partially (TCP/TLS reuse); inference is external |
| **`queue_ms`** | **`79.25 / 88.64 ms`** | **`75.71 / 89.31 ms`** | **`81.2%`** | **`3.9%`** | **Yes** — sequential `enqueue` + `delete` in `W8` |
| **`db_ms`** | `13.98 / 14.44 ms` | `14.25 / 16.20 ms` | `14.3%` | `0.7%` | **Yes** — minor overlap in `W7` |
| **`quota_ms`** | `2.55 / 0.75 ms` | `0.71 / 0.85 ms` | `2.6%` | `0.04%` | No (already `< 1 ms` steady state) |
| **`tool_ms`** | `1.58 / 0.66 ms` | `0.85 / 0.99 ms` | `1.6%` | `0.04%` | No (already `< 1 ms`) |
| **`policy_ms`** | `0.01 / 0.01 ms` | `0.00 / 0.01 ms` | `0.01%` | `< 0.01%` | No (negligible) |
| **`total_ms`** | **`97.62 / 105.67 ms`** | **`1,920.90 / 1,782.97 ms`** | `100%` | `100%` | — |

---

## 2. Optimizations Applied

1. **Persistent `httpx.AsyncClient` reuse** ([../src/agentos/llm/openai_compat.py](../src/agentos/llm/openai_compat.py)):
   - Lazily creates one `httpx.AsyncClient` per adapter instance (loop-safe, `keepalive_expiry=30.0s`) with explicit `aclose()` cleanup wired in [../src/agentos/workers/main.py](../src/agentos/workers/main.py) and [../benchmarks/live_suite.py](../benchmarks/live_suite.py).
   - Eliminates repeated TCP + TLS handshakes on every LLM call after turn 1.
2. **Parallel SQS hand-back in `W8`** ([../src/agentos/workers/runner.py](../src/agentos/workers/runner.py)):
   - `queue_ms` accounted for **81.2%** of non-LLM runtime overhead because `enqueue(run_id)` (~44 ms) and `delete(receipt_handle)` (~44 ms) ran sequentially.
   - Changed to `asyncio.gather(self.queue.enqueue(run_id), self._delete_if_present(receipt_handle))`. Crash safety is preserved by the stuck-run sweeper and SQS visibility timeout.
3. **Parallel `W7` persistence** ([../src/agentos/workers/runner.py](../src/agentos/workers/runner.py)):
   - `mark_step_completed` and `append_trajectory` operate on independent tables (`steps` vs. append-only `trajectory`); overlapped via `asyncio.gather`.

---

## 3. Before vs. After Results

### Per-Turn Profile (`fix-off-by-one-slice`, 3 trials)

| Metric | Simulated Before | Simulated After | Delta | `gpt-6-luna` Before | `gpt-6-luna` After | Delta |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`queue_ms` (median/turn)** | `88.64 ms` | **`46.94 ms`** | **`-47.0%`** | `89.31 ms` | **`46.56 ms`** | **`-47.9%`** |
| **`llm_ms` (mean/turn)** | `0.03 ms` | `0.03 ms` | `0.0%` | `1,829.18 ms` | **`1,250.49 ms`** | **`-31.6%`** |
| **`db_ms` (mean/turn)** | `13.98 ms` | `14.31 ms` | `+2.4%` | `14.25 ms` | `13.54 ms` | `-5.0%` |
| **`total_ms` (mean/turn)** | `97.62 ms` | **`65.77 ms`** | **`-32.6%`** | `1,920.90 ms` | **`1,311.89 ms`** | **`-31.7%`** |

### Full End-to-End Suite (`benchmarks/live_suite.py --k 3`, 18 real-LLM runs)

| Suite / Metric | Before (PR #13) | After (PR #14) | Delta |
| :--- | :---: | :---: | :---: |
| **`openai/gpt-6-luna` `pass@1` / `pass^3`** | `100.0%` / `100.0%` | `100.0%` / `100.0%` | — |
| **`openai/gpt-6-luna` `p50`** | `4,898.97 ms` | **`4,058.65 ms`** | **`-840.32 ms` (`-17.2%`)** |
| **`openai/gpt-6-luna` `p95`** | `6,759.19 ms` | **`5,680.97 ms`** | **`-1,078.22 ms` (`-16.0%`)** |
| **Durability `lost_reply_idempotency` (`ON`)** | `557.18 ms` | **`434.45 ms`** | **`-122.73 ms` (`-22.0%`)** |
| **Durability `lost_reply_idempotency` (`OFF`)** | `413.31 ms` | **`342.20 ms`** | **`-71.11 ms` (`-17.2%`)** |
| **Durability `llm_replay_recovery`** | `56.91 ms` (`0` LLM calls) | `61.65 ms` (`0` LLM calls) | noise |
| **Durability `lease_reaper_recovery`** | `54.07 ms` | `54.33 ms` | noise |

---

## 4. Remaining Bottlenecks & Caveats
- **External LLM inference (`~95%` of real-LLM turn time)** is inherently bounded by OpenAI's server latency (~1.0–1.5 s/call).
- `llm_ms` deltas between separate benchmark runs also include natural API/network variance alongside the removed TCP+TLS handshake overhead.
- `queue_ms` (`~46 ms` per SQS call) reflects local ElasticMQ/boto3 round-trip latency inside `asyncio.to_thread`.

## 5. Reproduce
```bash
docker compose up -d
python -m pytest -v
python -m benchmarks.live_suite --k 3 --json-out benchmarks/results/latency_opt_results.json
```
