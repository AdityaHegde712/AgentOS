"""Unit tests for WorkerRunner (W1-W8) and LeaseReaper."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from agentos.core.interfaces import LLMPlan, ToolRegistry
from agentos.core.retry import RetryPolicy
from agentos.core.state_machine import RunStatus, StepStatus
from agentos.llm.simulated import SimulatedLLMAdapter
from agentos.tools.filesystem import EditFileTool, ReadFileTool, SearchFilesTool
from agentos.workers import reaper
from agentos.workers.runner import WorkerRunner


class FakeRepo:
    def __init__(self) -> None:
        self.runs: dict[str, dict[str, Any]] = {}
        self.steps: dict[str, list[dict[str, Any]]] = {}
        self.trajectory: dict[str, list[dict[str, Any]]] = {}

    def seed_run(self, run_id: str, agent_name: str, input_payload: dict[str, Any]) -> None:
        self.runs[run_id] = {
            "run_id": run_id,
            "agent_name": agent_name,
            "input_payload": input_payload,
            "status": RunStatus.QUEUED.value,
        }
        self.steps.setdefault(run_id, [])
        self.trajectory.setdefault(run_id, [])

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        run = self.runs.get(run_id)
        if run is None:
            return None
        return {**run, "steps": list(self.steps.get(run_id, []))}

    async def update_run_status(
        self,
        run_id: str,
        expected_from: RunStatus | str,
        new_status: RunStatus | str,
        *,
        final_answer: str | None = None,
    ) -> bool:
        run = self.runs.get(run_id)
        if run is None or run["status"] != RunStatus(expected_from).value:
            return False
        run["status"] = RunStatus(new_status).value
        if final_answer is not None:
            run["final_answer"] = final_answer
        return True

    async def touch_run(self, run_id: str) -> None:
        return None

    async def upsert_step_plan(
        self, run_id: str, step_no: int, action: str, llm_plan: dict[str, Any]
    ) -> None:
        steps = self.steps.setdefault(run_id, [])
        for s in steps:
            if s["step_no"] == step_no:
                if s["status"] == StepStatus.PLANNED.value:
                    s["action"] = action
                    s["llm_plan"] = llm_plan
                return
        steps.append(
            {
                "run_id": run_id,
                "step_no": step_no,
                "action": action,
                "llm_plan": llm_plan,
                "status": StepStatus.PLANNED.value,
                "attempt_count": 0,
                "result": None,
            }
        )

    async def mark_step_in_progress(self, run_id: str, step_no: int, idempotency_key: str) -> None:
        for s in self.steps[run_id]:
            if s["step_no"] == step_no:
                s["status"] = StepStatus.IN_PROGRESS.value
                s["idempotency_key"] = idempotency_key
                s["attempt_count"] += 1
                return
        raise LookupError(step_no)

    async def mark_step_completed(self, run_id: str, step_no: int, result: dict[str, Any]) -> None:
        for s in self.steps[run_id]:
            if s["step_no"] == step_no:
                s["status"] = StepStatus.COMPLETED.value
                s["result"] = result
                return
        raise LookupError(step_no)

    async def append_trajectory(
        self,
        run_id: str,
        step_no: int,
        event_type: str,
        payload: dict[str, Any],
        latency_ms: int | None = None,
        cost_usd: float | None = None,
    ) -> None:
        self.trajectory.setdefault(run_id, []).append(
            {
                "run_id": run_id,
                "step_no": step_no,
                "event_type": event_type,
                "payload": payload,
                "latency_ms": latency_ms,
                "cost_usd": cost_usd,
            }
        )

    async def get_trajectory(self, run_id: str) -> list[dict[str, Any]]:
        return list(self.trajectory.get(run_id, []))


class FakeQueue:
    def __init__(self) -> None:
        self.items: list[tuple[str, int]] = []
        self.deleted: list[str] = []
        self.heartbeats: list[str] = []
        self._counter = 0

    async def enqueue(self, run_id: str, *, delay_seconds: int = 0) -> None:
        self.items.append((run_id, delay_seconds))

    async def receive(
        self, *, wait_time_seconds: int = 20, visibility_timeout: int = 30
    ) -> tuple[str, str] | None:
        if not self.items:
            return None
        run_id, _ = self.items.pop(0)
        self._counter += 1
        return run_id, f"rh-{self._counter}"

    async def delete(self, receipt_handle: str) -> None:
        self.deleted.append(receipt_handle)

    async def heartbeat(self, receipt_handle: str, visibility_timeout: int) -> None:
        self.heartbeats.append(receipt_handle)


class FakeQuota:
    def __init__(self, allowed: bool, retry_after: float = 0.0) -> None:
        self.allowed = allowed
        self.retry_after = retry_after

    async def acquire(self, tenant_id: str, tool_name: str) -> tuple[bool, float]:
        return self.allowed, self.retry_after


def _build_registry(root: Path) -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(SearchFilesTool(root_dir=root))
    reg.register(ReadFileTool(root_dir=root))
    reg.register(EditFileTool(root_dir=root))
    return reg


async def test_worker_runner_completes_file_agent_round_robin(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("item=TODO", encoding="utf-8")

    repo = FakeRepo()
    queue = FakeQueue()
    llm = SimulatedLLMAdapter()
    runner = WorkerRunner(repo=repo, queue=queue, llm=llm, tools=_build_registry(tmp_path))

    repo.seed_run(
        "run1",
        "file_agent",
        {"path": "notes.txt", "query": "TODO", "find": "TODO", "replace": "DONE"},
    )
    await queue.enqueue("run1")

    # 3 tool turns + 1 final done turn = 4 turns
    for _ in range(4):
        assert await runner.run_once() is True
    assert await runner.run_once() is False

    assert repo.runs["run1"]["status"] == RunStatus.COMPLETED.value
    assert target.read_text(encoding="utf-8") == "item=DONE"
    assert len(queue.deleted) == 4
    tool_events = [e for e in repo.trajectory["run1"] if e["event_type"] == "TOOL_CALL"]
    assert [e["payload"]["tool"] for e in tool_events] == [
        "search_files",
        "read_file",
        "edit_file",
    ]


async def test_worker_runner_reuses_saved_llm_plan_on_recovery(tmp_path: Path) -> None:
    target = tmp_path / "notes.txt"
    target.write_text("before", encoding="utf-8")

    repo = FakeRepo()
    queue = FakeQueue()
    llm = SimulatedLLMAdapter()
    runner = WorkerRunner(repo=repo, queue=queue, llm=llm, tools=_build_registry(tmp_path))

    repo.seed_run("run2", "file_agent", {"path": "notes.txt"})
    saved_plan = LLMPlan(
        tool="edit_file",
        args={"path": "notes.txt", "find": "before", "replace": "after"},
    ).model_dump()
    await repo.upsert_step_plan("run2", 1, "edit_file", saved_plan)
    await repo.mark_step_in_progress("run2", 1, "run2-step1")

    status = await runner.process_run("run2", receipt_handle="rh-1")

    assert status == RunStatus.QUEUED
    assert llm.calls_made == 0
    assert target.read_text(encoding="utf-8") == "after"
    assert queue.deleted == ["rh-1"]


async def test_worker_runner_blocks_disallowed_tool(tmp_path: Path) -> None:
    class BadLLM:
        async def plan_next_step(
            self, agent_name: str, input_payload: dict, history: list
        ) -> LLMPlan:
            return LLMPlan(tool="delete_database", args={})

    repo = FakeRepo()
    queue = FakeQueue()
    runner = WorkerRunner(
        repo=repo, queue=queue, llm=BadLLM(), tools=_build_registry(tmp_path)
    )
    repo.seed_run("run3", "bad_agent", {})

    status = await runner.process_run("run3", receipt_handle="rh-bad")

    assert status == RunStatus.FAILED
    assert repo.runs["run3"]["status"] == RunStatus.FAILED.value
    assert queue.deleted == ["rh-bad"]


async def test_worker_runner_paces_rate_limited_step(tmp_path: Path) -> None:
    repo = FakeRepo()
    queue = FakeQueue()
    runner = WorkerRunner(
        repo=repo,
        queue=queue,
        llm=SimulatedLLMAdapter(),
        tools=_build_registry(tmp_path),
        quotas=FakeQuota(allowed=False, retry_after=1.4),
    )
    repo.seed_run("run4", "file_agent", {"path": "notes.txt"})

    status = await runner.process_run("run4", receipt_handle="rh-q")

    assert status == RunStatus.QUEUED
    assert queue.items == [("run4", 2)]
    assert queue.deleted == ["rh-q"]


async def test_worker_runner_fails_when_retries_exhausted(tmp_path: Path) -> None:
    class BrokenTool:
        name = "read_file"
        is_side_effect = False

        async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
            raise RuntimeError("disk error")

    reg = ToolRegistry()
    reg.register(BrokenTool())

    repo = FakeRepo()
    queue = FakeQueue()
    runner = WorkerRunner(
        repo=repo,
        queue=queue,
        llm=SimulatedLLMAdapter(),
        tools=reg,
        retry_policy=RetryPolicy(max_attempts=2, immediate=True),
    )
    repo.seed_run("run5", "file_agent", {"path": "notes.txt"})
    # Seed step 1 as completed so next planned step is read_file
    await repo.upsert_step_plan("run5", 1, "search_files", {"tool": "search_files"})
    await repo.mark_step_in_progress("run5", 1, "run5-step1")
    await repo.mark_step_completed("run5", 1, {"matches": ["notes.txt"]})

    status = await runner.process_run("run5", receipt_handle="rh-err")

    assert status == RunStatus.FAILED
    assert any(e["event_type"] == "RETRY" for e in repo.trajectory["run5"])


async def test_worker_runner_sends_heartbeats_for_slow_tool(tmp_path: Path) -> None:
    class SlowReadTool:
        name = "read_file"
        is_side_effect = False

        async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
            await asyncio.sleep(0.06)
            return {"content": "ok"}

    reg = ToolRegistry()
    reg.register(SlowReadTool())
    repo = FakeRepo()
    queue = FakeQueue()
    runner = WorkerRunner(
        repo=repo,
        queue=queue,
        llm=SimulatedLLMAdapter(),
        tools=reg,
        heartbeat_interval_s=0.02,
    )
    repo.seed_run("run6", "file_agent", {"path": "notes.txt"})
    await repo.upsert_step_plan("run6", 1, "search_files", {"tool": "search_files"})
    await repo.mark_step_in_progress("run6", 1, "run6-step1")
    await repo.mark_step_completed("run6", 1, {"matches": ["notes.txt"]})

    await runner.process_run("run6", receipt_handle="rh-hb")

    assert len(queue.heartbeats) >= 1


async def test_lease_reaper_requeues_or_fails_stale_runs(monkeypatch) -> None:
    repo = FakeRepo()
    queue = FakeQueue()
    repo.seed_run("run-recover", "file_agent", {})
    repo.runs["run-recover"]["status"] = RunStatus.RUNNING.value
    repo.seed_run("run-exhaust", "file_agent", {})
    repo.runs["run-exhaust"]["status"] = RunStatus.RUNNING.value

    async def fake_find_stale(*args, **kwargs) -> list[dict[str, Any]]:
        return [
            {"run_id": "run-recover", "step_no": 1, "attempt_count": 2},
            {"run_id": "run-exhaust", "step_no": 1, "attempt_count": 5},
        ]

    monkeypatch.setattr(reaper, "find_stale_in_progress_runs", fake_find_stale)
    affected = await reaper.reap_once(repo, queue, lease_ttl_seconds=60, max_attempts=5)

    assert affected == ["run-recover", "run-exhaust"]
    assert repo.runs["run-recover"]["status"] == RunStatus.QUEUED.value
    assert repo.runs["run-exhaust"]["status"] == RunStatus.FAILED.value
    assert queue.items == [("run-recover", 0)]


async def test_completed_run_stores_final_answer() -> None:
    repo, queue = FakeRepo(), FakeQueue()
    repo.seed_run("run-1", "mixed_workload_agent", {"num_steps": 0})
    runner = WorkerRunner(
        repo=repo, queue=queue, llm=SimulatedLLMAdapter(), tools=ToolRegistry()
    )

    status = await runner.process_run("run-1")

    assert status == RunStatus.COMPLETED
    assert repo.runs["run-1"]["final_answer"] == "Completed 0 steps."
