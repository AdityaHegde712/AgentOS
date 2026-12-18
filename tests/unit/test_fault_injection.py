"""Unit tests for deterministic fault-injection helpers."""

import pytest

from agentos.testing.fault_injection import (
    InjectedFailureError,
    LostReplyError,
    LostReplyInjector,
    NoOpFaultInjector,
    OutageError,
    OutageInjector,
    RandomFailureInjector,
    SimulatedCrashError,
    WorkerCrashInjector,
)


def test_noop_injector_never_fails() -> None:
    injector = NoOpFaultInjector()
    injector.maybe_fail_before("refund")
    injector.maybe_fail_after("refund")


def test_random_failure_injector_is_deterministic_with_seed() -> None:
    inj_a = RandomFailureInjector(failure_rate=0.5, seed=123)
    inj_b = RandomFailureInjector(failure_rate=0.5, seed=123)

    results_a = []
    results_b = []
    for _ in range(10):
        for inj, out in ((inj_a, results_a), (inj_b, results_b)):
            try:
                inj.maybe_fail_before("refund")
                out.append(True)
            except InjectedFailureError:
                out.append(False)

    assert results_a == results_b
    assert not all(results_a)


def test_outage_injector_recovers_after_duration() -> None:
    now = 100.0
    injector = OutageInjector(outage_duration_s=10.0, clock=lambda: now)

    with pytest.raises(OutageError):
        injector.maybe_fail_before("refund")

    now = 109.9
    with pytest.raises(OutageError):
        injector.maybe_fail_before("refund")

    now = 110.0
    injector.maybe_fail_before("refund")


def test_lost_reply_injector_fails_only_after_operation() -> None:
    injector = LostReplyInjector(failure_rate=1.0, seed=1)
    injector.maybe_fail_before("refund")
    with pytest.raises(LostReplyError):
        injector.maybe_fail_after("refund")


def test_worker_crash_injector_crashes_on_target_call() -> None:
    injector = WorkerCrashInjector(crash_on_call=2)
    injector.maybe_fail_before("refund")
    injector.maybe_fail_after("refund")

    injector.maybe_fail_before("refund")
    with pytest.raises(SimulatedCrashError):
        injector.maybe_fail_after("refund")
