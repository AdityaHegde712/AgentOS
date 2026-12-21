# Real-LLM Smoke Test

Date: 2026-12-20 (local; run timestamps below are UTC, 2026-12-21).

## Setup

| Item | Value |
|---|---|
| Provider | `openrouter` |
| Model | `nvidia/nemotron-3.5-lightning:free` |
| Agent | `file_agent` |
| Input | Replace `TODO` with `DONE` in a two-line `notes.txt` |
| Services | PostgreSQL (port 5433), ElasticMQ, Redis (port 6380), one worker |

## Results

| Check | Result |
|---|---|
| `scripts/check_llm.py` | PASS, 1858 ms, model listed by provider |
| `POST /runs` (one run) | PASS, `COMPLETED`, file edited correctly |
| Submit to `COMPLETED` | 27.0 s |
| LLM calls | 3, all HTTP 200 |
| Cost recorded | $0.00 |

| Step | Tool | Time since previous event |
|---|---|---|
| 1 | `edit_file` | 12.3 s from submit to saved plan |
| 2 | `read_file` | 7.4 s from step 1 done to saved plan |
| 3 | done | 7.2 s from step 2 done to `COMPLETED` |

The model edited first and then read the file to confirm the change.

## Issues

1. **Nemotron Ultra was unavailable.** `nvidia/nemotron-3-ultra-550b-a55b:free` returned HTTP 400
   `DEGRADED function cannot be invoked` on all four probes, so Lightning was used instead.
2. **LLM errors stop the worker (not exercised in this run).** The adapter raises `ValueError` on
   HTTP errors and malformed JSON. `WorkerRunner` does not catch it, so the worker process would
   exit with the run left in `RUNNING`.
3. **The final answer is not stored.** `WorkerRunner` marks the run `COMPLETED` without saving
   `final_answer`.
4. **Cost budget depends on the provider.** The adapter records `usage.cost` when the response has
   it and `0.0` otherwise.

The sample is a single run on a trivial task. It shows the path works end to end, not how reliable
the model is.
