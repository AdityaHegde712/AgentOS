"""TTL Lease Reaper: recovers steps stuck in IN_PROGRESS after worker crashes."""

from __future__ import annotations

import asyncio
from typing import Any

from agentos.core.state_machine import RunStatus, StepStatus
from agentos.observability.logging import get_logger

logger = get_logger("agentos.reaper")


async def find_stale_in_progress_runs(
    repo: Any,
    *,
    lease_ttl_seconds: int = 60,
) -> list[dict[str, Any]]:
    """Return runs whose active IN_PROGRESS step has exceeded lease_ttl_seconds."""
    async with repo._pool.connection() as conn:
        cur = await conn.execute(
            """
            SELECT s.run_id, s.step_no, s.attempt_count
            FROM steps s
            JOIN runs r ON r.run_id = s.run_id
            WHERE r.status = %s
              AND s.status = %s
              AND s.updated_at < now() - make_interval(secs => %s)
            ORDER BY s.updated_at
            """,
            (RunStatus.RUNNING.value, StepStatus.IN_PROGRESS.value, lease_ttl_seconds),
        )
        return await cur.fetchall()


async def reap_once(
    repo: Any,
    queue: Any,
    *,
    lease_ttl_seconds: int = 60,
    max_attempts: int = 5,
) -> list[str]:
    """Recover or fail runs with expired IN_PROGRESS leases. Returns affected run_ids."""
    stale = await find_stale_in_progress_runs(repo, lease_ttl_seconds=lease_ttl_seconds)
    affected: list[str] = []

    for row in stale:
        run_id = row["run_id"]
        if row["attempt_count"] >= max_attempts:
            moved = await repo.update_run_status(
                run_id, RunStatus.RUNNING, RunStatus.FAILED
            )
            if moved:
                logger.error(
                    "lease_reaper_failed_max_attempts",
                    run_id=run_id,
                    step_no=row["step_no"],
                    attempt_count=row["attempt_count"],
                )
                affected.append(run_id)
        else:
            moved = await repo.update_run_status(
                run_id, RunStatus.RUNNING, RunStatus.QUEUED
            )
            if moved:
                await repo.touch_run(run_id)
                await queue.enqueue(run_id)
                logger.warning(
                    "lease_reaper_requeued_run",
                    run_id=run_id,
                    step_no=row["step_no"],
                    attempt_count=row["attempt_count"],
                )
                affected.append(run_id)

    return affected


async def run_reaper_loop(
    repo: Any,
    queue: Any,
    *,
    interval_seconds: float = 30.0,
    lease_ttl_seconds: int = 60,
    max_attempts: int = 5,
    stop_event: asyncio.Event | None = None,
) -> None:
    """Periodically scan for expired IN_PROGRESS leases until stop_event is set."""
    while stop_event is None or not stop_event.is_set():
        await reap_once(
            repo,
            queue,
            lease_ttl_seconds=lease_ttl_seconds,
            max_attempts=max_attempts,
        )
        if stop_event is None:
            await asyncio.sleep(interval_seconds)
        else:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
            except TimeoutError:
                pass
