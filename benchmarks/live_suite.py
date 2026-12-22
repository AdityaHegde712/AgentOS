"""Live-runtime benchmark suite for AgentOS (Phase 5 Track A).

Combines three industry-grounded layers in one deterministic pipeline:
1. SWE-bench-inspired workload: 6 sandboxed Python bugfix tasks graded by pytest.
2. τ-bench consistency metric: pass@1 and pass^k (all-k trials passed).
3. Temporal/DBOS durability metrics: lost-reply idempotency, LLM replay savings,
   and LeaseReaper recovery time against live PostgreSQL, ElasticMQ, and Redis.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import selectors
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import boto3
from dotenv import load_dotenv
from redis.asyncio import Redis

from agentos.core.interfaces import LLMAdapter, LLMPlan, ToolRegistry
from agentos.core.quotas import RedisTokenBucket
from agentos.core.retry import RetryPolicy
from agentos.core.state_machine import RunStatus
from agentos.db.repository import Repository
from agentos.llm.openai_compat import (
    PROVIDERS,
    OpenAICompatibleLLMAdapter,
    build_llm_adapter_from_env,
)
from agentos.llm.simulated import SimulatedLLMAdapter
from agentos.testing.fault_injection import LostReplyInjector
from agentos.tools.filesystem import EditFileTool, ReadFileTool, SearchFilesTool
from agentos.workers.reaper import reap_once
from agentos.workers.runner import SQSWorkerQueue, WorkerRunner
from benchmarks.run_suite import percentile
from benchmarks.tasks.catalog import TASKS, CodingTask, grade_task, materialize_task


class _OnceFaultInjector:
    """Injects a single fault on the first call, then behaves as a no-op."""

    def __init__(self, inner: LostReplyInjector) -> None:
        self._inner = inner
        self._fired = False

    def maybe_fail_before(self, operation: str) -> None:
        return None

    def maybe_fail_after(self, operation: str) -> None:
        if not self._fired:
            self._fired = True
            self._inner.maybe_fail_after(operation)


def _build_fs_registry(root: Path, edit_tool: EditFileTool | None = None) -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(SearchFilesTool(root_dir=root))
    reg.register(ReadFileTool(root_dir=root))
    reg.register(edit_tool or EditFileTool(root_dir=root))
    return reg


def _describe_llm(llm: LLMAdapter) -> str:
    if isinstance(llm, OpenAICompatibleLLMAdapter):
        return f"{llm.__class__.__name__}({llm.model})"
    return llm.__class__.__name__


async def _run_task_trial(
    *,
    repo: Repository,
    worker_queue: SQSWorkerQueue,
    quotas: RedisTokenBucket,
    task: CodingTask,
    trial_idx: int,
    llm_factory: Any = SimulatedLLMAdapter,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix=f"agentos-{task.task_id}-") as tmp:
        sandbox = Path(tmp)
        materialize_task(task, sandbox)

        llm: LLMAdapter = llm_factory()
        is_simulated = isinstance(llm, SimulatedLLMAdapter)
        task_input = (
            task.to_file_agent_input()
            if is_simulated
            else {"task": task.description, "path": task.filename}
        )
        max_turns = 6 if is_simulated else 12
        runner = WorkerRunner(
            repo=repo,
            queue=worker_queue,
            llm=llm,
            tools=_build_fs_registry(sandbox),
            quotas=quotas,
            worker_id=f"bench-worker-{trial_idx}",
        )

        run_id = f"bench-{task.task_id}-t{trial_idx}-{uuid.uuid4().hex[:6]}"
        await repo.create_run(run_id, "file_agent", task_input)
        await worker_queue.enqueue(run_id)

        t0 = time.monotonic()
        try:
            for _ in range(max_turns):
                processed = await runner.run_once()
                if not processed:
                    break
                run = await repo.get_run(run_id)
                if run and run["status"] in (RunStatus.COMPLETED.value, RunStatus.FAILED.value):
                    break
        finally:
            if hasattr(llm, "aclose"):
                await llm.aclose()
        latency_ms = round((time.monotonic() - t0) * 1000, 2)

        run = await repo.get_run(run_id)
        completed = run is not None and run["status"] == RunStatus.COMPLETED.value
        graded_pass, output = grade_task(task, sandbox) if completed else (False, "run incomplete")

        return {
            "task_id": task.task_id,
            "trial": trial_idx,
            "run_id": run_id,
            "completed": completed,
            "passed": completed and graded_pass,
            "latency_ms": latency_ms,
            "llm_calls": getattr(llm, "calls_made", len(run["steps"]) if run else 0),
            "grader_output": output.splitlines()[-1] if output else "",
        }


async def _run_durability_suite(
    *,
    repo: Repository,
    worker_queue: SQSWorkerQueue,
    quotas: RedisTokenBucket,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []

    # 1. Lost-reply idempotency ablation (ON vs OFF)
    for enforce in (True, False):
        with tempfile.TemporaryDirectory(prefix="agentos-idem-") as tmp:
            sandbox = Path(tmp)
            target = sandbox / "counter.txt"
            target.write_text("value=0", encoding="utf-8")

            injector = _OnceFaultInjector(LostReplyInjector(failure_rate=1.0, seed=1))
            edit_tool = EditFileTool(
                root_dir=sandbox,
                enforce_idempotency=enforce,
                injector=injector,
            )
            runner = WorkerRunner(
                repo=repo,
                queue=worker_queue,
                llm=SimulatedLLMAdapter(),
                tools=_build_fs_registry(sandbox, edit_tool=edit_tool),
                retry_policy=RetryPolicy(max_attempts=3, immediate=True),
                quotas=quotas,
                worker_id="bench-durability",
            )
            run_id = f"dur-idem-{int(enforce)}-{uuid.uuid4().hex[:6]}"
            await repo.create_run(
                run_id,
                "file_agent",
                {"path": "counter.txt", "query": "value", "find": "value=0", "replace": "value=1"},
            )
            await worker_queue.enqueue(run_id)
            t0 = time.monotonic()
            for _ in range(6):
                await runner.run_once()
                run = await repo.get_run(run_id)
                if run and run["status"] in (RunStatus.COMPLETED.value, RunStatus.FAILED.value):
                    break
            elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
            run = await repo.get_run(run_id)
            status = run["status"] if run else "MISSING"
            # When enforce=False, second attempt sees "value=1" already written and errors out
            duplicate_attempts = max(0, edit_tool.edit_count - 1)
            results.append(
                {
                    "experiment": "lost_reply_idempotency",
                    "policy": f"idempotency={'ON' if enforce else 'OFF'}",
                    "status": status,
                    "edit_count": edit_tool.edit_count,
                    "duplicate_side_effects": duplicate_attempts,
                    "latency_ms": elapsed_ms,
                }
            )

    # 2. LLM Replay after mid-step crash
    with tempfile.TemporaryDirectory(prefix="agentos-replay-") as tmp:
        sandbox = Path(tmp)
        target = sandbox / "replay.txt"
        target.write_text("before", encoding="utf-8")

        llm = SimulatedLLMAdapter()
        runner = WorkerRunner(
            repo=repo,
            queue=worker_queue,
            llm=llm,
            tools=_build_fs_registry(sandbox),
            quotas=quotas,
            worker_id="bench-replay",
        )
        run_id = f"dur-replay-{uuid.uuid4().hex[:6]}"
        await repo.create_run(run_id, "file_agent", {"path": "replay.txt"})
        saved_plan = LLMPlan(
            tool="edit_file",
            args={"path": "replay.txt", "find": "before", "replace": "after"},
        ).model_dump()
        await repo.upsert_step_plan(run_id, 1, "edit_file", saved_plan)
        await repo.mark_step_in_progress(run_id, 1, f"{run_id}-step1")

        t0 = time.monotonic()
        await runner.process_run(run_id)
        recovery_ms = round((time.monotonic() - t0) * 1000, 2)
        results.append(
            {
                "experiment": "llm_replay_recovery",
                "policy": "llm_replay=ON",
                "status": "RECOVERED" if target.read_text(encoding="utf-8") == "after" else "FAIL",
                "llm_calls_on_recovery": llm.calls_made,
                "duplicate_side_effects": 0,
                "recovery_ms": recovery_ms,
            }
        )

    # 3. LeaseReaper recovery of stale IN_PROGRESS step
    run_id = f"dur-reaper-{uuid.uuid4().hex[:6]}"
    await repo.create_run(run_id, "file_agent", {"path": "x.txt"})
    await repo.update_run_status(run_id, RunStatus.QUEUED, RunStatus.RUNNING)
    await repo.upsert_step_plan(run_id, 1, "read_file", {"tool": "read_file", "args": {}})
    await repo.mark_step_in_progress(run_id, 1, f"{run_id}-step1")
    await asyncio.sleep(1.1)

    t0 = time.monotonic()
    recovered = await reap_once(repo, worker_queue, lease_ttl_seconds=1, max_attempts=5)
    reap_ms = round((time.monotonic() - t0) * 1000, 2)
    run = await repo.get_run(run_id)
    results.append(
        {
            "experiment": "lease_reaper_recovery",
            "policy": "ttl=1s",
            "status": run["status"] if run else "MISSING",
            "recovered": run_id in recovered,
            "duplicate_side_effects": 0,
            "recovery_ms": reap_ms,
        }
    )

    return results


def _resolve_llm_entries(matrix_path: Path | None) -> list[tuple[str, Any]]:
    """Return list of (label, llm_factory) pairs from matrix JSON or env fallback."""
    if matrix_path is not None and matrix_path.exists():
        raw = json.loads(matrix_path.read_text(encoding="utf-8"))
        entries: list[tuple[str, Any]] = []
        for provider, models in raw.items():
            if provider not in PROVIDERS:
                raise ValueError(f"Unknown provider '{provider}' in {matrix_path}")
            base_url, key_env = PROVIDERS[provider]
            api_key = os.environ.get(key_env, "").strip()
            if not api_key:
                raise ValueError(f"{key_env} must be set for matrix provider '{provider}'")
            for model in models:
                label = f"{provider}/{model}"

                def _factory(
                    _base: str = base_url,
                    _key: str = api_key,
                    _model: str = model,
                ) -> OpenAICompatibleLLMAdapter:
                    return OpenAICompatibleLLMAdapter(
                        base_url=_base,
                        api_key=_key,
                        model=_model,
                    )

                entries.append((label, _factory))
        if entries:
            return entries
        return [("SimulatedLLMAdapter", SimulatedLLMAdapter)]

    llm = build_llm_adapter_from_env()
    return [(_describe_llm(llm), build_llm_adapter_from_env)]


def _render_markdown(payload: dict[str, Any]) -> str:
    summary = payload["task_summary"]
    lines = [
        "# AgentOS Live Benchmark Report",
        "",
        "**Pipeline**: SWE-bench-inspired 6-task suite + τ-bench `pass^k` "
        "+ Temporal/DBOS durability.",
        "**Runtime**: Live PostgreSQL, ElasticMQ SQS, Redis Token Bucket, and `WorkerRunner`.",
        f"**Trials per task (`k`)**: `{summary['k']}`",
        "",
        "---",
        "",
        "## 1. Multi-Model SWE-bench-Inspired Suite & τ-bench `pass^k`",
        "",
        "| Model | pass@1 | pass^k | p50 (ms) | p95 (ms) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for m in payload.get("models", []):
        ms = m["task_summary"]
        lines.append(
            f"| `{m['model']}` | {ms['pass_at_1']:.1%} | {ms['pass_hat_k']:.1%} | "
            f"{ms['p50_ms']} | {ms['p95_ms']} |"
        )

    lines.extend(
        [
            "",
            "## 2. Temporal / DBOS Durability & Recovery Suite (Simulated Baseline)",
            "",
            "| Experiment | Policy | Status | Key Metric | Latency / Recovery (ms) |",
            "| :--- | :--- | :--- | :--- | :---: |",
        ]
    )
    for row in payload["durability"]:
        if row["experiment"] == "lost_reply_idempotency":
            metric = f"edits={row['edit_count']}, dupes={row['duplicate_side_effects']}"
            ms = row["latency_ms"]
        elif row["experiment"] == "llm_replay_recovery":
            metric = f"llm_calls_on_recovery={row['llm_calls_on_recovery']}"
            ms = row["recovery_ms"]
        else:
            metric = f"recovered={row['recovered']}"
            ms = row["recovery_ms"]
        lines.append(
            f"| `{row['experiment']}` | `{row['policy']}` | `{row['status']}` | {metric} | {ms} |"
        )

    lines.extend(
        [
            "",
            "## 3. Limitations",
            "- Durability ablations use `SimulatedLLMAdapter` (deterministic, zero-cost).",
            "- Task suite is intentionally small (6 standalone Python modules) "
            "rather than full SWE-bench-lite Docker repos.",
            "",
            "## 4. Reproduce",
            "```bash",
            "docker compose up -d",
            "python -m benchmarks.live_suite --matrix benchmarks/matrix.json --k 3",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


async def run_live_suite(
    *,
    k: int,
    json_out: Path,
    md_out: Path,
    matrix_path: Path | None = None,
) -> dict[str, Any]:
    load_dotenv()
    dsn = os.environ.get("POSTGRES_DSN", "postgresql://agentos:agentos@localhost:5432/agentos")
    sqs_endpoint = os.environ.get("SQS_ENDPOINT_URL", "http://localhost:9324")
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

    entries = _resolve_llm_entries(matrix_path)

    repo = await Repository.connect(dsn)
    await repo.init_schema()
    redis_client = Redis.from_url(redis_url)
    sqs_client = boto3.client(
        "sqs",
        endpoint_url=sqs_endpoint,
        region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
        aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
        aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
    )
    queue_name = f"bench-{uuid.uuid4().hex[:8]}"
    queue_url = sqs_client.create_queue(QueueName=queue_name)["QueueUrl"]
    worker_queue = SQSWorkerQueue(sqs_client, queue_url)
    quotas = RedisTokenBucket(redis_client, capacity=50, refill_per_second=50.0)

    try:
        model_results: list[dict[str, Any]] = []
        for label, factory in entries:
            print(f"[live_suite] running {len(TASKS)} tasks x k={k} for {label}", flush=True)
            trials: list[dict[str, Any]] = []
            per_task: list[dict[str, Any]] = []
            for task in TASKS:
                task_trials = []
                for idx in range(1, k + 1):
                    res = await _run_task_trial(
                        repo=repo,
                        worker_queue=worker_queue,
                        quotas=quotas,
                        task=task,
                        trial_idx=idx,
                        llm_factory=factory,
                    )
                    trials.append(res)
                    task_trials.append(res)
                passed_count = sum(1 for t in task_trials if t["passed"])
                per_task.append(
                    {
                        "task_id": task.task_id,
                        "passed": passed_count,
                        "all_passed": passed_count == k,
                        "p50_ms": round(percentile([t["latency_ms"] for t in task_trials], 50), 2),
                    }
                )
            all_latencies = [t["latency_ms"] for t in trials]
            first_trials = [t for t in trials if t["trial"] == 1]
            model_results.append(
                {
                    "model": label,
                    "task_summary": {
                        "num_tasks": len(TASKS),
                        "k": k,
                        "pass_at_1": sum(1 for t in first_trials if t["passed"])
                        / len(first_trials),
                        "pass_hat_k": sum(1 for r in per_task if r["all_passed"]) / len(per_task),
                        "p50_ms": round(percentile(all_latencies, 50), 2),
                        "p95_ms": round(percentile(all_latencies, 95), 2),
                    },
                    "per_task": per_task,
                    "trials": trials,
                }
            )

        durability = await _run_durability_suite(
            repo=repo,
            worker_queue=worker_queue,
            quotas=quotas,
        )

        payload = {
            "llm_adapter": model_results[0]["model"],
            "task_summary": model_results[0]["task_summary"],
            "per_task": model_results[0]["per_task"],
            "trials": model_results[0]["trials"],
            "models": model_results,
            "durability": durability,
        }

        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(_render_markdown(payload), encoding="utf-8")
        return payload
    finally:
        sqs_client.delete_queue(QueueUrl=queue_url)
        await redis_client.aclose()
        await repo.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run AgentOS live-runtime benchmark suite.")
    parser.add_argument("--k", type=int, default=3, help="Trials per task for pass^k.")
    parser.add_argument(
        "--matrix",
        type=Path,
        default=None,
        help="Optional JSON matrix mapping provider -> list of model IDs.",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=Path("benchmarks/results/live_results.json"),
    )
    parser.add_argument(
        "--md-out",
        type=Path,
        default=Path("docs/LIVE_BENCHMARK_REPORT.md"),
    )
    args = parser.parse_args()

    coro = run_live_suite(
        k=args.k,
        json_out=args.json_out,
        md_out=args.md_out,
        matrix_path=args.matrix,
    )
    if sys.platform == "win32":
        asyncio.run(
            coro,
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    else:
        asyncio.run(coro)


if __name__ == "__main__":
    main()
