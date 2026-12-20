"""Finite state machine for AgentOS runs and steps."""

from __future__ import annotations

from enum import StrEnum


class RunStatus(StrEnum):
    """Lifecycle states for an agent run."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class StepStatus(StrEnum):
    """Lifecycle states for an individual step within a run."""

    PLANNED = "PLANNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class InvalidStateTransitionError(ValueError):
    """Raised when a run or step attempts an illegal state transition."""


VALID_RUN_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    RunStatus.QUEUED: frozenset({RunStatus.RUNNING, RunStatus.FAILED}),
    RunStatus.RUNNING: frozenset(
        {
            RunStatus.WAITING_APPROVAL,
            RunStatus.QUEUED,
            RunStatus.COMPLETED,
            RunStatus.FAILED,
        }
    ),
    RunStatus.WAITING_APPROVAL: frozenset({RunStatus.QUEUED, RunStatus.FAILED}),
    RunStatus.COMPLETED: frozenset(),
    RunStatus.FAILED: frozenset(),
}

VALID_STEP_TRANSITIONS: dict[StepStatus, frozenset[StepStatus]] = {
    StepStatus.PLANNED: frozenset({StepStatus.IN_PROGRESS, StepStatus.FAILED}),
    StepStatus.IN_PROGRESS: frozenset({StepStatus.COMPLETED, StepStatus.FAILED}),
    StepStatus.COMPLETED: frozenset(),
    StepStatus.FAILED: frozenset(),
}


def validate_run_transition(
    from_status: RunStatus | str,
    to_status: RunStatus | str,
) -> RunStatus:
    """Validate and return the target RunStatus, or raise InvalidStateTransitionError."""
    current = RunStatus(from_status)
    target = RunStatus(to_status)
    if target not in VALID_RUN_TRANSITIONS[current]:
        raise InvalidStateTransitionError(
            f"Illegal run transition: {current.value} -> {target.value}"
        )
    return target


def validate_step_transition(
    from_status: StepStatus | str,
    to_status: StepStatus | str,
) -> StepStatus:
    """Validate and return the target StepStatus, or raise InvalidStateTransitionError."""
    current = StepStatus(from_status)
    target = StepStatus(to_status)
    if target not in VALID_STEP_TRANSITIONS[current]:
        raise InvalidStateTransitionError(
            f"Illegal step transition: {current.value} -> {target.value}"
        )
    return target


def make_idempotency_key(run_id: str, step_no: int) -> str:
    """Build the deterministic idempotency key for a run step."""
    if not run_id:
        raise ValueError("run_id must be non-empty")
    if step_no < 1:
        raise ValueError("step_no must be >= 1")
    return f"{run_id}-step{step_no}"
