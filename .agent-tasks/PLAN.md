# AgentOS Phase 5 Execution Plan (Real LLM & Reference Benchmarks)

*Prior Phase 0–4 plan is archived in `.agent-tasks/archived/phase0-4/PLAN.md`.*

**Goal**: Integrate real OpenAI-compatible LLM adapters (OpenAI Luna + OpenRouter free models) and replace simulator-only numbers with live-runtime durability, `pass^k`, and SWE-bench-inspired benchmark evidence.

**Parallel Track Ownership**:
- **Track A (Aditya)**: Live-runtime benchmark harness, 5–10 task SWE-bench-inspired file-edit suite with deterministic `pytest` grading, τ-bench `pass^k` runner, Temporal/DBOS durability metrics, and final benchmark report.
- **Track B (Nitish)**: Unified `OpenAICompatibleLLMAdapter` (OpenAI + OpenRouter), `scripts/check_llm.py` connectivity probe, worker env wiring (`LLM_PROVIDER`), and real-LLM smoke test using OpenRouter.

---

## Track A (Aditya) — `feat/phase5-live-benchmarks`
- **Scope**:
  - `benchmarks/tasks/` — Curated 5–10 small sandboxed Python bugfix/edit tasks (text-to-text, deterministic `pytest` grading).
  - `benchmarks/live_suite.py` — Runs tasks against live PostgreSQL, ElasticMQ, Redis, and `WorkerRunner`:
    - **Temporal/DBOS metrics**: recovery time (worker crash / lost reply), duplicate side-effect rate (target `0%`), LLM-replay savings, and `p50`/`p95` latency.
    - **τ-bench `pass^k`**: repeat each task `k=3` times and report all-`k` pass rate.
  - Update `docs/BENCHMARK_REPORT.md` with live-runtime vs. simulator results using relative links only.
- **Exit Criteria**:
  - All 5–10 tasks pass deterministic grading with `SimulatedLLMAdapter`.
  - Live durability suite passes with `0` duplicate side effects and produces reproducible JSON/Markdown results.
  - `python -m pytest -v` and `ruff check .` pass cleanly.

## Track B (Nitish / Claude) — `feat/phase5-llm-adapter`
- **Scope**:
  - `src/agentos/llm/openai_compat.py` — Unified `OpenAICompatibleLLMAdapter` implementing `LLMAdapter` protocol from `src/agentos/core/interfaces.py`.
  - `scripts/check_llm.py` — CLI connectivity probe listing/verifying configured model against OpenAI or OpenRouter.
  - Wire `LLM_PROVIDER=simulated|openai|openrouter` selector into `src/agentos/workers/main.py` (without breaking `simulated` default).
  - Run one real-LLM smoke test on `file_agent` using Nitish's OpenRouter key and record findings in `docs/LLM_SMOKE_REPORT.md`.
- **Exit Criteria**:
  - Unit tests (mocked HTTP via `httpx.MockTransport`) verify request/response parsing and error handling.
  - `scripts/check_llm.py` succeeds with a real OpenRouter key.
  - `LLM_PROVIDER=simulated` remains the default with zero regression in existing tests.
