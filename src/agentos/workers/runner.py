"""Turn-based async worker runner implementing W1-W8 with heartbeats and LLM replay."""

from __future__ import annotations

import asyncio
import json
import math
import time
from dataclasses import asdict, dataclass
from typing import Any

from agentos.core.interfaces import LLMAdapter, LLMError, LLMPlan, ToolRegistry
from agentos.core.policy import PolicyDecision, evaluate_policy
from agentos.core.retry import RetryPolicy, retry_async
from agentos.core.state_machine import RunStatus, StepStatus, make_idempotency_key
from agentos.db.trajectory import append_trajectory
from agentos.observability.logging import bind_run_context, clear_run_context, get_logger
from agentos.observability.metrics import (
    ACTIVE_WORKERS,
    STEP_DURATION_SECONDS,
    STEP_RETRIES_TOTAL,
)

logger = get_logger("agentos.worker")

# Capped below the sweeper's 120s threshold so a delayed retry is not enqueued twice.
MAX_LLM_RETRY_DELAY_S = 90


@dataclass
class TurnTiming:
    """Per-turn wall-clock timing breakdown in milliseconds."""

    run_id: str
    step_no: int = 0
    tool: str = ""
    db_ms: float = 0.0
    llm_ms: float = 0.0
    policy_ms: float = 0.0
    quota_ms: float = 0.0
    tool_ms: float = 0.0
    queue_ms: float = 0.0
    total_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            k: round(v, 3) if isinstance(v, float) else v
            for k, v in asdict(self).items()
        }


class SQSWorkerQueue:
    """Async SQS queue adapter for workers (pull, heartbeat, delete, re-enqueue)."""

    def __init__(self, client: Any, queue_url: str) -> None:
        self._client = client
        self._queue_url = queue_url

    async def receive(
        self,
        *,
        wait_time_seconds: int = 20,
        visibility_timeout: int = 30,
    ) -> tuple[str, str] | None:
        """Long-poll one message and return (run_id, receipt_handle) or None."""
        resp = await asyncio.to_thread(
            self._client.receive_message,
            QueueUrl=self._queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=wait_time_seconds,
            VisibilityTimeout=visibility_timeout,
        )
        messages = resp.get("Messages", [])
        if not messages:
            return None
        msg = messages[0]
        body = json.loads(msg["Body"])
        return body["run_id"], msg["ReceiptHandle"]

    async def heartbeat(self, receipt_handle: str, visibility_timeout: int) -> None:
        """Extend SQS visibility timeout for an in-flight message."""
        await asyncio.to_thread(
            self._client.change_message_visibility,
            QueueUrl=self._queue_url,
            ReceiptHandle=receipt_handle,
            VisibilityTimeout=visibility_timeout,
        )

    async def delete(self, receipt_handle: str) -> None:
        """Delete a processed message from SQS."""
        await asyncio.to_thread(
            self._client.delete_message,
            QueueUrl=self._queue_url,
            ReceiptHandle=receipt_handle,
        )

    async def enqueue(self, run_id: str, *, delay_seconds: int = 0) -> None:
        """Push run_id to the back of SQS (round-robin hand-back or quota delay)."""
        kwargs: dict[str, Any] = {
            "QueueUrl": self._queue_url,
            "MessageBody": json.dumps({"run_id": run_id}),
        }
        if delay_seconds > 0:
            kwargs["DelaySeconds"] = min(delay_seconds, 900)
        await asyncio.to_thread(self._client.send_message, **kwargs)


class WorkerRunner:
    """Executes one turn (W1-W8) per run message with zero in-memory run state."""

    def __init__(
        self,
        *,
        repo: Any,
        queue: Any,
        llm: LLMAdapter,
        tools: ToolRegistry,
        retry_policy: RetryPolicy | None = None,
        llm_retry_policy: RetryPolicy | None = None,
        quotas: Any | None = None,
        worker_id: str = "worker-1",
        visibility_timeout_s: int = 30,
        heartbeat_interval_s: float = 10.0,
        max_cost_usd: float = 1.0,
        tenant_id: str = "default",
    ) -> None:
        self.repo = repo
        self.queue = queue
        self.llm = llm
        self.tools = tools
        self.retry_policy = retry_policy or RetryPolicy()
        self.llm_retry_policy = llm_retry_policy or RetryPolicy(
            max_attempts=5, base_delay_s=5.0, max_delay_s=60.0, jitter=False
        )
        self.quotas = quotas
        self.worker_id = worker_id
        self.visibility_timeout_s = visibility_timeout_s
        self.heartbeat_interval_s = heartbeat_interval_s
        self.max_cost_usd = max_cost_usd
        self.tenant_id = tenant_id
        self.last_turn_timing: TurnTiming | None = None
        self.turn_timings: list[TurnTiming] = []

    async def _heartbeat_loop(self, receipt_handle: str, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self.heartbeat_interval_s)
            except TimeoutError:
                await self.queue.heartbeat(receipt_handle, self.visibility_timeout_s)

    async def _delete_if_present(self, receipt_handle: str | None) -> float:
        if receipt_handle is None:
            return 0.0
        t0 = time.perf_counter()
        await self.queue.delete(receipt_handle)
        return (time.perf_counter() - t0) * 1000.0

    async def process_run(
        self,
        run_id: str,
        *,
        receipt_handle: str | None = None,
    ) -> RunStatus:
        """Execute a single turn (W2-W8) for run_id and return its resulting RunStatus."""
        hb_stop = asyncio.Event()
        hb_task: asyncio.Task[None] | None = None
        if receipt_handle is not None:
            hb_task = asyncio.create_task(self._heartbeat_loop(receipt_handle, hb_stop))

        timing = TurnTiming(run_id=run_id)
        turn_start = time.perf_counter()
        bind_run_context(run_id=run_id, worker_id=self.worker_id)
        try:
            return await self._execute_turn(run_id, receipt_handle=receipt_handle, timing=timing)
        finally:
            timing.total_ms = (time.perf_counter() - turn_start) * 1000.0
            self.last_turn_timing = timing
            self.turn_timings.append(timing)
            logger.info("turn_timing", **timing.to_dict())
            hb_stop.set()
            if hb_task is not None:
                await asyncio.gather(hb_task, return_exceptions=True)
            clear_run_context()

    async def _execute_turn(
        self,
        run_id: str,
        *,
        receipt_handle: str | None,
        timing: TurnTiming,
    ) -> RunStatus:
        # W2: Read bookmark & atomically claim QUEUED -> RUNNING
        t0 = time.perf_counter()
        run = await self.repo.get_run(run_id)
        timing.db_ms += (time.perf_counter() - t0) * 1000.0
        if run is None:
            timing.queue_ms += await self._delete_if_present(receipt_handle)
            return RunStatus.FAILED

        t0 = time.perf_counter()
        claimed = await self.repo.update_run_status(
            run_id, RunStatus.QUEUED, RunStatus.RUNNING
        )
        timing.db_ms += (time.perf_counter() - t0) * 1000.0
        if not claimed:
            timing.queue_ms += await self._delete_if_present(receipt_handle)
            return RunStatus(run["status"])

        steps: list[dict[str, Any]] = run.get("steps", [])
        completed_steps = [s for s in steps if s["status"] == StepStatus.COMPLETED.value]
        active_step = next(
            (
                s
                for s in steps
                if s["status"] in (StepStatus.PLANNED.value, StepStatus.IN_PROGRESS.value)
            ),
            None,
        )
        step_no = active_step["step_no"] if active_step else len(completed_steps) + 1
        timing.step_no = step_no
        bind_run_context(step_no=step_no)

        # W3: Think (with LLM Replay)
        if active_step is not None and active_step.get("llm_plan") is not None:
            plan = LLMPlan.model_validate(active_step["llm_plan"])
        else:
            t_llm = time.perf_counter()
            try:
                plan = await self.llm.plan_next_step(
                    run["agent_name"], run["input_payload"], completed_steps
                )
            except ValueError as exc:
                timing.llm_ms += (time.perf_counter() - t_llm) * 1000.0
                return await self._handle_llm_error(
                    run_id, step_no, exc, receipt_handle=receipt_handle
                )
            timing.llm_ms += (time.perf_counter() - t_llm) * 1000.0
            if not plan.done:
                t0 = time.perf_counter()
                await self.repo.upsert_step_plan(
                    run_id, step_no, plan.tool or "", plan.model_dump()
                )
                await append_trajectory(
                    self.repo,
                    run_id,
                    step_no,
                    "LLM_PLAN",
                    plan.model_dump(),
                    cost_usd=plan.cost_usd,
                )
                timing.db_ms += (time.perf_counter() - t0) * 1000.0

        if plan.done:
            t0 = time.perf_counter()
            await self.repo.update_run_status(
                run_id,
                RunStatus.RUNNING,
                RunStatus.COMPLETED,
                final_answer=plan.final_answer,
            )
            timing.db_ms += (time.perf_counter() - t0) * 1000.0
            timing.queue_ms += await self._delete_if_present(receipt_handle)
            logger.info("run_completed")
            return RunStatus.COMPLETED

        # W4: Policy check (code-enforced interceptor)
        t0 = time.perf_counter()
        trajectory = await self.repo.get_trajectory(run_id)
        timing.db_ms += (time.perf_counter() - t0) * 1000.0
        prior_cost = sum(float(row.get("cost_usd") or 0.0) for row in trajectory)
        tool_name = plan.tool or ""
        timing.tool = tool_name

        t_pol = time.perf_counter()
        policy_res = evaluate_policy(
            tool_name, plan.args, prior_cost, max_cost_usd=self.max_cost_usd
        )
        timing.policy_ms += (time.perf_counter() - t_pol) * 1000.0

        t0 = time.perf_counter()
        await append_trajectory(
            self.repo,
            run_id,
            step_no,
            "POLICY",
            {"decision": policy_res.decision.value, "reason": policy_res.reason},
        )
        timing.db_ms += (time.perf_counter() - t0) * 1000.0

        if policy_res.decision == PolicyDecision.BLOCK:
            t0 = time.perf_counter()
            await self.repo.update_run_status(run_id, RunStatus.RUNNING, RunStatus.FAILED)
            timing.db_ms += (time.perf_counter() - t0) * 1000.0
            timing.queue_ms += await self._delete_if_present(receipt_handle)
            logger.warning("step_blocked_by_policy", tool=tool_name, reason=policy_res.reason)
            return RunStatus.FAILED

        if policy_res.decision == PolicyDecision.NEEDS_APPROVAL:
            already_approved = any(
                row["event_type"] == "APPROVAL"
                and row["step_no"] >= step_no - 1
                and row["payload"].get("approved") is True
                for row in trajectory
            )
            if not already_approved:
                t0 = time.perf_counter()
                await self.repo.update_run_status(
                    run_id, RunStatus.RUNNING, RunStatus.WAITING_APPROVAL
                )
                timing.db_ms += (time.perf_counter() - t0) * 1000.0
                timing.queue_ms += await self._delete_if_present(receipt_handle)
                logger.info("run_waiting_approval", tool=tool_name)
                return RunStatus.WAITING_APPROVAL

        # W5: Mark started with deterministic idempotency key
        idempotency_key = make_idempotency_key(run_id, step_no)
        t0 = time.perf_counter()
        await self.repo.mark_step_in_progress(run_id, step_no, idempotency_key)
        timing.db_ms += (time.perf_counter() - t0) * 1000.0

        # W6: Quota check + tool execution with bounded retries
        if self.quotas is not None:
            t_q = time.perf_counter()
            allowed, retry_after = await self.quotas.acquire(self.tenant_id, tool_name)
            timing.quota_ms += (time.perf_counter() - t_q) * 1000.0
            if not allowed:
                delay_s = max(1, int(math.ceil(retry_after)))
                t0 = time.perf_counter()
                await self.repo.update_run_status(run_id, RunStatus.RUNNING, RunStatus.QUEUED)
                timing.db_ms += (time.perf_counter() - t0) * 1000.0
                t_enq = time.perf_counter()
                await self.queue.enqueue(run_id, delay_seconds=delay_s)
                timing.queue_ms += (time.perf_counter() - t_enq) * 1000.0
                timing.queue_ms += await self._delete_if_present(receipt_handle)
                logger.info("step_rate_limited", tool=tool_name, delay_seconds=delay_s)
                return RunStatus.QUEUED

        tool = self.tools.get(tool_name)
        started_at = time.monotonic()

        def _on_retry(attempt: int, exc: BaseException, delay: float) -> None:
            STEP_RETRIES_TOTAL.labels(tool=tool_name, reason=type(exc).__name__).inc()
            logger.warning(
                "tool_retry",
                tool=tool_name,
                attempt=attempt,
                delay_s=round(delay, 3),
                error=str(exc),
            )

        try:
            result = await retry_async(
                lambda: tool.execute(plan.args, idempotency_key),
                policy=self.retry_policy,
                on_retry=_on_retry,
            )
        except Exception as exc:
            elapsed = time.monotonic() - started_at
            timing.tool_ms += elapsed * 1000.0
            STEP_DURATION_SECONDS.labels(tool=tool_name, status="failed").observe(elapsed)
            t0 = time.perf_counter()
            await self.repo.update_run_status(run_id, RunStatus.RUNNING, RunStatus.FAILED)
            await append_trajectory(
                self.repo,
                run_id,
                step_no,
                "RETRY",
                {"tool": tool_name, "error": str(exc), "exhausted": True},
                latency_ms=int(elapsed * 1000),
            )
            timing.db_ms += (time.perf_counter() - t0) * 1000.0
            timing.queue_ms += await self._delete_if_present(receipt_handle)
            logger.error("step_failed_retries_exhausted", tool=tool_name, error=str(exc))
            return RunStatus.FAILED

        elapsed = time.monotonic() - started_at
        timing.tool_ms += elapsed * 1000.0
        STEP_DURATION_SECONDS.labels(tool=tool_name, status="completed").observe(elapsed)

        # W7: Remember (independent step update + append-only trajectory insert)
        t0 = time.perf_counter()
        await asyncio.gather(
            self.repo.mark_step_completed(run_id, step_no, result),
            append_trajectory(
                self.repo,
                run_id,
                step_no,
                "TOOL_CALL",
                {"tool": tool_name, "idempotency_key": idempotency_key, "result": result},
                latency_ms=int(elapsed * 1000),
            ),
        )
        # W8: Hand back to queue for round-robin turn scheduling
        await self.repo.update_run_status(run_id, RunStatus.RUNNING, RunStatus.QUEUED)
        timing.db_ms += (time.perf_counter() - t0) * 1000.0
        t_q = time.perf_counter()
        await asyncio.gather(
            self.queue.enqueue(run_id),
            self._delete_if_present(receipt_handle),
        )
        timing.queue_ms += (time.perf_counter() - t_q) * 1000.0
        logger.info("step_completed_handed_back", tool=tool_name)
        return RunStatus.QUEUED

    async def _handle_llm_error(
        self,
        run_id: str,
        step_no: int,
        error: ValueError,
        *,
        receipt_handle: str | None,
    ) -> RunStatus:
        """Re-queue the run with backoff if the error may pass, otherwise fail it.

        Attempts are counted from the trajectory so the limit survives worker restarts.
        """
        trajectory = await self.repo.get_trajectory(run_id)
        attempt = 1 + sum(
            row["event_type"] == "RETRY"
            and row["step_no"] == step_no
            and row["payload"].get("stage") == "llm"
            for row in trajectory
        )
        retryable = isinstance(error, LLMError) and error.retryable
        exhausted = not retryable or attempt >= self.llm_retry_policy.max_attempts
        await append_trajectory(
            self.repo,
            run_id,
            step_no,
            "RETRY",
            {"stage": "llm", "attempt": attempt, "error": str(error), "exhausted": exhausted},
        )

        if exhausted:
            await self.repo.update_run_status(run_id, RunStatus.RUNNING, RunStatus.FAILED)
            await self._delete_if_present(receipt_handle)
            logger.error("llm_failed", attempt=attempt, error=str(error))
            return RunStatus.FAILED

        backoff_s = self.llm_retry_policy.compute_delay(attempt)
        delay_s = min(
            math.ceil(max(backoff_s, error.retry_after_s or 0.0)), MAX_LLM_RETRY_DELAY_S
        )
        STEP_RETRIES_TOTAL.labels(tool="llm", reason=type(error).__name__).inc()
        await self.repo.update_run_status(run_id, RunStatus.RUNNING, RunStatus.QUEUED)
        await self.queue.enqueue(run_id, delay_seconds=delay_s)
        await self._delete_if_present(receipt_handle)
        logger.warning("llm_retry", attempt=attempt, delay_s=delay_s, error=str(error))
        return RunStatus.QUEUED

    async def run_once(self) -> bool:
        """Poll one message from SQS and execute a turn. Returns True if work was processed."""
        item = await self.queue.receive(
            wait_time_seconds=20, visibility_timeout=self.visibility_timeout_s
        )
        if item is None:
            return False
        run_id, receipt_handle = item
        ACTIVE_WORKERS.inc()
        try:
            await self.process_run(run_id, receipt_handle=receipt_handle)
        finally:
            ACTIVE_WORKERS.dec()
        return True

    async def run_forever(self, stop_event: asyncio.Event | None = None) -> None:
        """Continuously poll SQS and execute turns until stop_event is set."""
        while stop_event is None or not stop_event.is_set():
            await self.run_once()
