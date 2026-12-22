# Nitish / Claude Execution Spec (Phase 5 — Track B)

Read `docs/DESIGN.md`, `.agent-tasks/DECISIONS.md` (ADR-006), and `.agent-tasks/PLAN.md` (it has been updated) first. Prior Phase 0–4 spec is archived in `.agent-tasks/archived/phase0-4/NITISH_CLAUDE_PLAN.md`.

You own **Track B (Phase 5): Real LLM Adapter & Connectivity Smoke Test**.

## Mandatory Rules
1. **Git Workflow (Full Mode)**:
   - Branch off `dev`: `git checkout dev && git pull && git checkout -b feat/phase5-llm-adapter`.
   - Never commit directly to `main` or `dev`. Never merge your own PRs.
   - Use conventional commits (`feat:`, `test:`, `docs:`).
2. **Safety & Hygiene**:
   - NEVER inspect, read, print, or commit `.env` files or API keys.
   - Read keys only from `os.environ` at runtime (`OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `LLM_MODEL`, `LLM_PROVIDER`).
   - Use **relative links** only in Markdown files (never `file:///` absolute paths).
   - Do not modify `benchmarks/live_suite.py` or `benchmarks/tasks/` (owned by Track A).
   - Keep `LLM_PROVIDER=simulated` as the default so all existing tests stay deterministic.

---

## Tasks on `feat/phase5-llm-adapter`

1. **Create `src/agentos/llm/openai_compat.py`**:
   - Implement `OpenAICompatibleLLMAdapter` conforming to `LLMAdapter` (`src/agentos/core/interfaces.py`):
     ```python
     async def plan_next_step(
         self,
         agent_name: str,
         input_payload: dict[str, Any],
         history: list[dict[str, Any]],
     ) -> LLMPlan
     ```
   - Use `httpx.AsyncClient` against `{base_url}/chat/completions`:
     - `openai` default `base_url`: `https://api.openai.com/v1` (key env: `OPENAI_API_KEY`).
     - `openrouter` default `base_url`: `https://openrouter.ai/api/v1` (key env: `OPENROUTER_API_KEY`).
   - Prompt the model to return strict JSON matching `LLMPlan` (`tool`, `args`, `done`, `final_answer`).
   - Raise a clear `ValueError` on malformed JSON or HTTP errors (no silent fallbacks).
   - Provide helper `build_llm_adapter_from_env() -> LLMAdapter` returning `SimulatedLLMAdapter()` when `LLM_PROVIDER=simulated` (default).

2. **Create `scripts/check_llm.py`**:
   - Minimal CLI probe reading `LLM_PROVIDER`, `LLM_MODEL`, and the corresponding API key from `os.environ`.
   - Lists available models (or checks the configured `LLM_MODEL`) and sends one tiny text-to-text completion (`"Reply with JSON: {\"ok\": true}"`).
   - Prints pass/fail, latency in ms, and selected model ID (never prints the API key).

3. **Update `src/agentos/workers/main.py`**:
   - Replace hardcoded `SimulatedLLMAdapter()` with `build_llm_adapter_from_env()`.

4. **Add Unit Tests (`tests/unit/test_openai_compat_llm.py`)**:
   - Use `httpx.MockTransport` (zero network calls) to test:
     - Valid tool-call JSON response parses into `LLMPlan`.
     - Valid `done=true` response parses into `LLMPlan`.
     - Malformed JSON raises `ValueError`.
     - `build_llm_adapter_from_env()` defaults to `SimulatedLLMAdapter`.

5. **Real-LLM Smoke Test (Manual with Your (Nitish's) OpenRouter Key)**:
   - Run `python scripts/check_llm.py` with your OpenRouter key in your own `.env`/shell.
   - Run one live `file_agent` task via `POST /runs` and document results (model ID, latency, pass/fail, issues) in `docs/LLM_SMOKE_REPORT.md`.

## Verification Commands
```bash
python -m pytest tests/unit/test_openai_compat_llm.py -v
ruff check .
```
Open a PR from `feat/phase5-llm-adapter` targeting `dev`. You may draft PRs to be created and produce a title and summary for them.
