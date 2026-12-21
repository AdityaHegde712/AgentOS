"""LLM failures must not stop the worker or strand a run in RUNNING."""

from __future__ import annotations

from typing import Any

from agentos.core.interfaces import LLMError, LLMPlan, ToolRegistry
from agentos.core.state_machine import RunStatus
from agentos.workers.runner import WorkerRunner
from tests.unit.test_worker_runner_and_reaper import FakeQueue, FakeRepo


class FailingLLM:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def plan_next_step(
        self, agent_name: str, input_payload: dict[str, Any], history: list[dict[str, Any]]
    ) -> LLMPlan:
        raise self.error


def _runner(error: Exception) -> tuple[WorkerRunner, FakeRepo, FakeQueue]:
    repo, queue = FakeRepo(), FakeQueue()
    repo.seed_run("run-1", "file_agent", {})
    runner = WorkerRunner(repo=repo, queue=queue, llm=FailingLLM(error), tools=ToolRegistry())
    return runner, repo, queue


async def test_retryable_error_requeues_with_growing_delay() -> None:
    runner, repo, queue = _runner(LLMError("LLM HTTP 429", retryable=True))

    first = await runner.process_run("run-1", receipt_handle="rh-1")
    second = await runner.process_run("run-1", receipt_handle="rh-2")

    assert (first, second) == (RunStatus.QUEUED, RunStatus.QUEUED)
    assert queue.items == [("run-1", 5), ("run-1", 10)]
    assert queue.deleted == ["rh-1", "rh-2"]


async def test_provider_retry_after_is_honored_and_capped() -> None:
    runner, _, queue = _runner(LLMError("429", retryable=True, retry_after_s=30.2))
    await runner.process_run("run-1")
    assert queue.items == [("run-1", 31)]

    runner, _, queue = _runner(LLMError("429", retryable=True, retry_after_s=3600))
    await runner.process_run("run-1")
    assert queue.items == [("run-1", 90)]


async def test_run_fails_after_max_llm_attempts() -> None:
    runner, repo, queue = _runner(LLMError("LLM HTTP 429", retryable=True))

    statuses = [await runner.process_run("run-1") for _ in range(5)]

    assert statuses == [RunStatus.QUEUED] * 4 + [RunStatus.FAILED]
    assert repo.runs["run-1"]["status"] == RunStatus.FAILED.value
    assert len(queue.items) == 4
    assert repo.trajectory["run-1"][-1]["payload"]["exhausted"] is True


async def test_permanent_error_fails_run_at_once() -> None:
    for error in (LLMError("LLM HTTP 401", retryable=False), ValueError("unsupported agent")):
        runner, repo, queue = _runner(error)

        status = await runner.process_run("run-1", receipt_handle="rh-1")

        assert status == RunStatus.FAILED
        assert queue.items == []
        assert queue.deleted == ["rh-1"]
        assert repo.trajectory["run-1"][-1]["payload"]["error"] == str(error)
