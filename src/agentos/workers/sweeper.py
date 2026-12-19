"""Stuck-run sweeper: re-enqueue QUEUED runs whose SQS message was never sent."""

from __future__ import annotations

import asyncio
import logging
import os

from agentos.db.repository import Repository
from agentos.queueing import RunQueue

log = logging.getLogger(__name__)


async def sweep_once(repo: Repository, queue: RunQueue, older_than_seconds: int = 120) -> list[str]:
    run_ids = await repo.find_stuck_queued_runs(older_than_seconds)
    for run_id in run_ids:
        await queue.enqueue(run_id)
        await repo.touch_run(run_id)
    return run_ids


async def run_sweeper(
    repo: Repository,
    queue: RunQueue,
    interval_seconds: float = 60,
    older_than_seconds: int = 120,
) -> None:
    while True:
        try:
            swept = await sweep_once(repo, queue, older_than_seconds)
            if swept:
                log.info("sweeper re-enqueued %d runs", len(swept))
        except Exception:
            log.exception("sweeper iteration failed")
        await asyncio.sleep(interval_seconds)


async def _main() -> None:
    repo = await Repository.connect(
        os.environ.get("POSTGRES_DSN", "postgresql://agentos:agentos@localhost:5432/agentos")
    )
    await run_sweeper(repo, RunQueue.from_env())


if __name__ == "__main__":
    asyncio.run(_main(), loop_factory=asyncio.SelectorEventLoop)  # psycopg needs a selector loop
