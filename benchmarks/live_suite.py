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
from redis.asyncio import Redis

from agentos.core.interfaces import LLMPlan, ToolRegistry
from agentos.core.quotas import RedisTokenBucket
from agentos.core.retry import RetryPolicy
from agentos.core.state_machine import RunStatus
from agentos.db.repository import Repository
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


async def _run_task_trial(
    *,
    repo: Repository,
    worker_queue: SQSWorkerQueue,
    quotas: RedisTokenBucket,
    task: CodingTask,
    trial_idx: int,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix=f"agentos-{task.task_id}-") as tmp:
        sandbox = Path(tmp)
        materialize_task(task, sandbox)

        llm = SimulatedLLMAdapter()
        runner = WorkerRunner(
            repo=repo,
            queue=worker_queue,
            llm=llm,
            tools=_build_fs_registry(sandbox),
            quotas=quotas,
            worker_id=f"bench-worker-{trial_idx}",
        )

        run_id = f"bench-{task.task_id}-t{trial_idx}-{uuid.uuid4().hex[:6]}"
        await repo.create_run(run_id, "file_agent", task.to_file_agent_input())
        await worker_queue.enqueue(run_id)

        t0 = time.monotonic()
        for _ in range(6):
            processed = await runner.run_once()
            if not processed:
                break
            run = await repo.get_run(run_id)
            if run and run["status"] in (RunStatus.COMPLETED.value, RunStatus.FAILED.value):
                break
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
            "llm_calls": llm.calls_made,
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


def _render_markdown(payload: dict[str, Any]) -> str:
    summary = payload["task_summary"]
    lines = [
        "# AgentOS Live Benchmark Report",
        "",
        "**Pipeline**: SWE-bench-inspired 6-task suite + τ-bench `pass^k` "
        "+ Temporal/DBOS durability.",
        "**Runtime**: Live PostgreSQL, ElasticMQ SQS, Redis Token Bucket, and `WorkerRunner`.",
        f"**LLM Adapter**: `{payload['llm_adapter']}` | "
        f"**Trials per task (`k`)**: `{summary['k']}`",
        "",
        "---",
        "",
        "## 1. SWE-bench-Inspired Suite & τ-bench `pass^k`",
        "",
        f"- **`pass@1`**: `{summary['pass_at_1']:.1%}`",
        f"- **`pass^{summary['k']}`** (all trials passed): `{summary['pass_hat_k']:.1%}`",
        f"- **Latency**: `p50 = {summary['p50_ms']} ms`, `p95 = {summary['p95_ms']} ms`",
        "",
        "| Task ID | Trials Passed | pass^k | Median Latency (ms) |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for row in payload["per_task"]:
        lines.append(
            f"| `{row['task_id']}` | {row['passed']}/{summary['k']} | "
            f"{'PASS' if row['all_passed'] else 'FAIL'} | {row['p50_ms']} |"
        )

    lines.extend(
        [
            "",
            "## 2. Temporal / DBOS Durability & Recovery Suite",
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
            "- Default run uses `SimulatedLLMAdapter` "
            "(deterministic baseline, zero model variance).",
            "- Real-LLM `pass^k` runs require Track B's `OpenAICompatibleLLMAdapter`.",
            "- Task suite is intentionally small (6 standalone Python modules) "
            "rather than full SWE-bench-lite Docker repos.",
            "",
            "## 4. Reproduce",
            "```bash",
            "docker compose up -d",
            "python -m benchmarks.live_suite --k 3 --md-out docs/LIVE_BENCHMARK_REPORT.md",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


async def run_live_suite(*, k: int, json_out: Path, md_out: Path) -> dict[str, Any]:
    dsn = os.environ.get("POSTGRES_DSN", "postgresql://agentos:agentos@localhost:5432/agentos")
    sqs_endpoint = os.environ.get("SQS_ENDPOINT_URL", "http://localhost:9324")
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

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
        durability = await _run_durability_suite(
            repo=repo,
            worker_queue=worker_queue,
            quotas=quotas,
        )

        payload = {
            "llm_adapter": "SimulatedLLMAdapter",
            "task_summary": {
                "num_tasks": len(TASKS),
                "k": k,
                "pass_at_1": sum(1 for t in first_trials if t["passed"]) / len(first_trials),
                "pass_hat_k": sum(1 for r in per_task if r["all_passed"]) / len(per_task),
                "p50_ms": round(percentile(all_latencies, 50), 2),
                "p95_ms": round(percentile(all_latencies, 95), 2),
            },
            "per_task": per_task,
            "trials": trials,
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

    coro = run_live_suite(k=args.k, json_out=args.json_out, md_out=args.md_out)
    if sys.platform == "win32":
        asyncio.run(
            coro,
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    else:
        asyncio.run(coro)


if __name__ == "__main__":
    main()
