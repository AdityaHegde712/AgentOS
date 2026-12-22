"""Async PostgreSQL repository for runs and steps."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from agentos.core.state_machine import (
    RunStatus,
    StepStatus,
    make_idempotency_key,
)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class Repository:
    """Thin wrapper around an ``AsyncConnectionPool``."""

    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, dsn: str, *, min_size: int = 1, max_size: int = 10) -> Repository:
        pool = AsyncConnectionPool(
            dsn,
            min_size=min_size,
            max_size=max_size,
            open=False,
            kwargs={"row_factory": dict_row, "autocommit": True},
        )
        await pool.open(wait=True)
        return cls(pool)

    async def close(self) -> None:
        await self._pool.close()

    async def init_schema(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        async with self._pool.connection() as conn:
            await conn.execute(sql)

    async def create_run(self, run_id: str, agent_name: str, input_payload: dict) -> dict:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                INSERT INTO runs (run_id, agent_name, input_payload, status)
                VALUES (%s, %s, %s, %s)
                RETURNING *
                """,
                (run_id, agent_name, Jsonb(input_payload), RunStatus.QUEUED.value),
            )
            return await cur.fetchone()

    async def get_run(self, run_id: str) -> dict | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute("SELECT * FROM runs WHERE run_id = %s", (run_id,))
            run = await cur.fetchone()
        if run is None:
            return None
        run["steps"] = await self.get_steps(run_id)
        return run

    async def update_run_status(
        self,
        run_id: str,
        expected_from: RunStatus | str,
        new_status: RunStatus | str,
        *,
        final_answer: str | None = None,
    ) -> bool:
        """Atomically move a run to ``new_status`` iff it is currently ``expected_from``."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE runs
                SET status = %s, final_answer = COALESCE(%s, final_answer), updated_at = now()
                WHERE run_id = %s AND status = %s
                """,
                (
                    RunStatus(new_status).value,
                    final_answer,
                    run_id,
                    RunStatus(expected_from).value,
                ),
            )
            return cur.rowcount == 1

    async def get_steps(self, run_id: str) -> list[dict]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM steps WHERE run_id = %s ORDER BY step_no", (run_id,)
            )
            return await cur.fetchall()

    async def upsert_step_plan(
        self, run_id: str, step_no: int, action: str, llm_plan: dict[str, Any]
    ) -> None:
        """Save the LLM plan (status PLANNED). Never overwrites a step already past PLANNED."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO steps (run_id, step_no, idempotency_key, action, llm_plan, status)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id, step_no) DO UPDATE
                SET action = EXCLUDED.action, llm_plan = EXCLUDED.llm_plan, updated_at = now()
                WHERE steps.status = %s
                """,
                (
                    run_id,
                    step_no,
                    make_idempotency_key(run_id, step_no),
                    action,
                    Jsonb(llm_plan),
                    StepStatus.PLANNED.value,
                    StepStatus.PLANNED.value,
                ),
            )

    async def mark_step_in_progress(self, run_id: str, step_no: int, idempotency_key: str) -> None:
        """PLANNED/IN_PROGRESS -> IN_PROGRESS (re-entrant on retry); bumps ``attempt_count``."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE steps
                SET status = %s, idempotency_key = %s,
                    attempt_count = attempt_count + 1, updated_at = now()
                WHERE run_id = %s AND step_no = %s AND status IN (%s, %s)
                """,
                (
                    StepStatus.IN_PROGRESS.value,
                    idempotency_key,
                    run_id,
                    step_no,
                    StepStatus.PLANNED.value,
                    StepStatus.IN_PROGRESS.value,
                ),
            )
            if cur.rowcount != 1:
                raise LookupError(f"step {run_id}#{step_no} not in PLANNED/IN_PROGRESS")

    async def mark_step_completed(self, run_id: str, step_no: int, result: dict) -> None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                UPDATE steps SET status = %s, result = %s, updated_at = now()
                WHERE run_id = %s AND step_no = %s AND status = %s
                """,
                (
                    StepStatus.COMPLETED.value,
                    Jsonb(result),
                    run_id,
                    step_no,
                    StepStatus.IN_PROGRESS.value,
                ),
            )
            if cur.rowcount != 1:
                raise LookupError(f"step {run_id}#{step_no} not IN_PROGRESS")

    async def find_stuck_queued_runs(self, older_than_seconds: int = 120) -> list[str]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT run_id FROM runs
                WHERE status = %s AND updated_at < now() - make_interval(secs => %s)
                ORDER BY updated_at
                """,
                (RunStatus.QUEUED.value, older_than_seconds),
            )
            return [r["run_id"] for r in await cur.fetchall()]

    async def touch_run(self, run_id: str) -> None:
        """Bump ``updated_at`` so a just-re-enqueued run is not re-swept next tick."""
        async with self._pool.connection() as conn:
            await conn.execute(
                "UPDATE runs SET updated_at = now() WHERE run_id = %s AND status = %s",
                (run_id, RunStatus.QUEUED.value),
            )

    async def append_trajectory(
        self,
        run_id: str,
        step_no: int,
        event_type: str,
        payload: dict,
        latency_ms: int | None = None,
        cost_usd: float | None = None,
    ) -> None:
        """Insert an immutable trajectory row (append-only: no update/delete methods exist)."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO trajectory
                    (run_id, step_no, event_type, payload, latency_ms, cost_usd)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (run_id, step_no, event_type, Jsonb(payload), latency_ms, cost_usd),
            )

    async def get_trajectory(self, run_id: str) -> list[dict]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT * FROM trajectory WHERE run_id = %s ORDER BY id", (run_id,)
            )
            return await cur.fetchall()

    async def latest_step_no(self, run_id: str) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT COALESCE(MAX(step_no), 0) AS n FROM steps WHERE run_id = %s", (run_id,)
            )
            return (await cur.fetchone())["n"]
