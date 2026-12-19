"""Append-only trajectory writer."""

from __future__ import annotations

from agentos.db.repository import Repository

EVENT_TYPES = frozenset({"LLM_PLAN", "POLICY", "TOOL_CALL", "RETRY", "APPROVAL"})


async def append_trajectory(
    repo: Repository,
    run_id: str,
    step_no: int,
    event_type: str,
    payload: dict,
    latency_ms: int | None = None,
    cost_usd: float | None = None,
) -> None:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown trajectory event_type: {event_type}")
    await repo.append_trajectory(run_id, step_no, event_type, payload, latency_ms, cost_usd)
