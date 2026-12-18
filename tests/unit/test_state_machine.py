"""Unit tests for run and step state machine transitions."""

import pytest

from agentos.core.state_machine import (
    InvalidStateTransitionError,
    RunStatus,
    StepStatus,
    make_idempotency_key,
    validate_run_transition,
    validate_step_transition,
)


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (RunStatus.QUEUED, RunStatus.RUNNING),
        (RunStatus.QUEUED, RunStatus.FAILED),
        (RunStatus.RUNNING, RunStatus.WAITING_APPROVAL),
        (RunStatus.RUNNING, RunStatus.QUEUED),
        (RunStatus.RUNNING, RunStatus.COMPLETED),
        (RunStatus.RUNNING, RunStatus.FAILED),
        (RunStatus.WAITING_APPROVAL, RunStatus.QUEUED),
        (RunStatus.WAITING_APPROVAL, RunStatus.FAILED),
    ],
)
def test_valid_run_transitions(src: RunStatus, dst: RunStatus) -> None:
    assert validate_run_transition(src, dst) == dst


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (RunStatus.QUEUED, RunStatus.COMPLETED),
        (RunStatus.QUEUED, RunStatus.WAITING_APPROVAL),
        (RunStatus.WAITING_APPROVAL, RunStatus.COMPLETED),
        (RunStatus.COMPLETED, RunStatus.RUNNING),
        (RunStatus.FAILED, RunStatus.QUEUED),
    ],
)
def test_invalid_run_transitions_rejected(src: RunStatus, dst: RunStatus) -> None:
    with pytest.raises(InvalidStateTransitionError):
        validate_run_transition(src, dst)


def test_step_transitions() -> None:
    assert (
        validate_step_transition(StepStatus.PLANNED, StepStatus.IN_PROGRESS)
        == StepStatus.IN_PROGRESS
    )
    assert (
        validate_step_transition(StepStatus.IN_PROGRESS, StepStatus.COMPLETED)
        == StepStatus.COMPLETED
    )
    with pytest.raises(InvalidStateTransitionError):
        validate_step_transition(StepStatus.COMPLETED, StepStatus.IN_PROGRESS)


def test_make_idempotency_key() -> None:
    assert make_idempotency_key("run42", 2) == "run42-step2"
    with pytest.raises(ValueError):
        make_idempotency_key("", 1)
    with pytest.raises(ValueError):
        make_idempotency_key("run42", 0)
