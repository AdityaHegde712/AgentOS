# AgentOS Live E2E Verification Report

**Date**: 2026-12-19  
**Branch**: `feat/phase2-worker-runner`  
**Stack**: PostgreSQL 16, ElasticMQ 1.7.1, Redis 7, Prometheus, FastAPI (`:8000`), Worker (`:8001`)

---

## 1. Startup Bug Found & Fixed
- **Error**: `psycopg_pool.PoolTimeout` / `Psycopg cannot use the 'ProactorEventLoop' to run in async mode` on Windows.
- **Root Cause**: Python on Windows defaults to `ProactorEventLoop`, which `psycopg` v3 async pools do not support.
- **Fix**:
  - Updated [main.py](../src/agentos/workers/main.py) to pass `loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())` on `win32`.
  - Added [serve.py](../src/agentos/api/serve.py) (`python -m agentos.api.serve`) using the same `SelectorEventLoop` factory for Uvicorn on `win32`.

---

## 2. Live E2E Test (`file_agent` Simulated Workflow)

### Input
- Sandbox file: `sandbox/notes.txt` initialized to `status=TODO`.
- Request:
  ```http
  POST http://localhost:8000/runs
  Content-Type: application/json

  {"agent":"file_agent","input":{"path":"notes.txt","query":"TODO","find":"TODO","replace":"DONE"}}
  ```

### Output
- **Submission**: `202 Accepted` → `{"run_id": "run-6233e94956dc", "status": "QUEUED"}`
- **Duration**: `0.48s` (`02:46:48.364Z` → `02:46:48.844Z`)
- **Final Run Status**: `COMPLETED`
- **Steps Executed**:
  1. `search_files` (`run-6233e94956dc-step1`) → `COMPLETED` (matched `["notes.txt"]`)
  2. `read_file` (`run-6233e94956dc-step2`) → `COMPLETED`
  3. `edit_file` (`run-6233e94956dc-step3`) → `COMPLETED` (`bytes_written: 15`)
- **Trajectory Log** (`GET /runs/run-6233e94956dc/trajectory`): `9` immutable rows (`LLM_PLAN`, `POLICY`, `TOOL_CALL` × 3).
- **File Result** (`sandbox/notes.txt`): `status=DONE`.

---

## 3. Infrastructure & Observability Findings

| Check | Result | Notes |
| :--- | :--- | :--- |
| PostgreSQL (`:5432`) | **Healthy** | Schema initialized; `runs`, `steps`, and `trajectory` persisted. |
| Redis (`:6379`) | **Healthy** | Token-bucket quotas enforced without errors. |
| ElasticMQ SQS (`:9324`) | **Healthy** | Queues `agentos-runs` (30s visibility, DLQ `maxReceiveCount=3`) and `agentos-runs-dlq` created in 33ms. |
| ElasticMQ UI (`:9325`) | **Unavailable** | `softwaremill/elasticmq-native:1.7.1` does not serve the `rest-stats` UI even when enabled in `elasticmq.conf`. |
| Prometheus Targets (`:9090/targets`) | **Both `UP`** | `agentos-api` (`:8000`) and `agentos-worker` (`:8001`) scraped cleanly. |
| Prometheus Query `agentos_step_duration_seconds_count` | **Populated** | `search_files=1`, `read_file=1`, `edit_file=1` (`status="completed"`). |

---

## 4. Minor Follow-Ups
1. PowerShell `Set-Content -Encoding utf8` writes a UTF-8 BOM (`\xef\xbb\xbf`), which appeared in `read_file` output; harmless for this test.
2. Remove port `9325` mapping from `docker-compose.yml` (or switch to a UI-enabled SQS image) in a future cleanup PR.
