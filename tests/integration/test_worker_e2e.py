"""End-to-end integration tests for WorkerRunner and LeaseReaper."""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

from redis.asyncio import Redis

from agentos.core.interfaces import ToolRegistry
from agentos.core.quotas import RedisTokenBucket
from agentos.core.state_machine import RunStatus
from agentos.db.repository import Repository
from agentos.llm.simulated import SimulatedLLMAdapter
from agentos.queueing import RunQueue
from agentos.tools.filesystem import EditFileTool, ReadFileTool, SearchFilesTool
from agentos.workers.reaper import reap_once
from agentos.workers.runner import SQSWorkerQueue, WorkerRunner


async def test_worker_runner_e2e_with_postgres_elasticmq_and_redis(
    repo: Repository,
    sqs,
    queue: RunQueue,
    tmp_path: Path,
) -> None:
    sqs_client, queue_url = sqs
    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    redis_client = Redis.from_url(redis_url)

    target = tmp_path / "doc.txt"
    target.write_text("status=TODO", encoding="utf-8")

    tools = ToolRegistry()
    tools.register(SearchFilesTool(root_dir=tmp_path))
    tools.register(ReadFileTool(root_dir=tmp_path))
    tools.register(EditFileTool(root_dir=tmp_path))

    run_id = f"e2e-{uuid.uuid4().hex[:8]}"
    worker_queue = SQSWorkerQueue(sqs_client, queue_url)
    quotas = RedisTokenBucket(redis_client, capacity=20, refill_per_second=20.0)
    runner = WorkerRunner(
        repo=repo,
        queue=worker_queue,
        llm=SimulatedLLMAdapter(),
        tools=tools,
        quotas=quotas,
        worker_id="e2e-worker",
    )

    try:
        await repo.create_run(
            run_id,
            "file_agent",
            {"path": "doc.txt", "query": "TODO", "find": "TODO", "replace": "DONE"},
        )
        await queue.enqueue(run_id)

        for _ in range(4):
            processed = await runner.run_once()
            assert processed is True

        run = await repo.get_run(run_id)
        assert run is not None
        assert run["status"] == RunStatus.COMPLETED.value
        assert run["final_answer"] == "Updated 'doc.txt' successfully."
        assert len(run["steps"]) == 3
        assert target.read_text(encoding="utf-8") == "status=DONE"

        trajectory = await repo.get_trajectory(run_id)
        assert len(trajectory) >= 9
    finally:
        await redis_client.aclose()


async def test_lease_reaper_e2e_recovers_stale_in_progress_step(
    repo: Repository,
    sqs,
) -> None:
    sqs_client, queue_url = sqs
    run_id = f"e2e-stale-{uuid.uuid4().hex[:8]}"
    await repo.create_run(run_id, "file_agent", {"path": "x.txt"})
    await repo.update_run_status(run_id, RunStatus.QUEUED, RunStatus.RUNNING)
    await repo.upsert_step_plan(run_id, 1, "read_file", {"tool": "read_file", "args": {}})
    await repo.mark_step_in_progress(run_id, 1, f"{run_id}-step1")

    await asyncio.sleep(1.2)
    worker_queue = SQSWorkerQueue(sqs_client, queue_url)
    recovered = await reap_once(repo, worker_queue, lease_ttl_seconds=1, max_attempts=5)

    assert run_id in recovered
    run = await repo.get_run(run_id)
    assert run is not None
    assert run["status"] == RunStatus.QUEUED.value
