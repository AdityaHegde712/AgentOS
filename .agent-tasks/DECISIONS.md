# AgentOS Phase 5 Architecture Decision Records (ADRs)

*Prior Phase 0–4 ADRs are archived in `.agent-tasks/archived/phase0-4/DECISIONS.md`.*

## ADR-006: Unified OpenAI-Compatible LLM Adapter
- **Status**: Accepted
- **Decision**: Implement one `OpenAICompatibleLLMAdapter` using `httpx` that switches `base_url`, `api_key`, and `model` via environment variables (`LLM_PROVIDER`, `LLM_MODEL`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`).
- **Rationale**: Covers both OpenAI (Luna models) and OpenRouter (`openrouter/free` endpoints) with zero duplicate client code and no hardcoded rotating model IDs.
- **Safety**: Never inspect or commit `.env`. Connectivity is verified by running `scripts/check_llm.py`.

## ADR-007: Reference Benchmark Standard (3-Layer Lightweight Pipeline)
- **Status**: Accepted
- **Decision**: Combine three industry reference ideas into one deterministic, Docker-free benchmark pipeline:
  1. **Workload (SWE-bench-inspired, 5–10 tasks)**: Small sandboxed Python files edited via `search_files`, `read_file`, `edit_file` and graded deterministically with `pytest`.
  2. **Consistency Metric (τ-bench `pass^k`)**: Run each task `k=3`–`5` times and report how often *all* `k` trials pass.
  3. **Runtime Durability Metrics (Temporal / DBOS)**: Measure recovery time, duplicate side-effect rate (target `0%`), LLM-replay savings, and `p50`/`p95` latency against the live runtime and mixed light/heavy workload.
- **Rejected**: Full SWE-bench-lite with per-repo Docker images (deferred to AgentBench-R / P7).

## ADR-008: ElasticMQ Port Hygiene
- **Status**: Accepted
- **Decision**: Remove unused port `9325` mapping from `docker-compose.yml` and `rest-stats` from `infra/elasticmq.conf`.
- **Rationale**: `softwaremill/elasticmq-native:1.7.1` only serves SQS RPC on `:9324` and does not expose the `:9325` UI.
