"""Deterministic fault-injection helpers for crash, outage, and lost-reply experiments."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import Protocol


class InjectedFailureError(RuntimeError):
    """Base error raised by fault injectors."""


class OutageError(InjectedFailureError):
    """Raised when a simulated downstream outage is active."""


class LostReplyError(InjectedFailureError):
    """Raised after a side-effect succeeds to simulate a lost network reply."""


class SimulatedCrashError(BaseException):
    """Raised to simulate an abrupt worker crash (not caught by standard Exception handlers)."""


class FaultInjector(Protocol):
    """Hook interface invoked before and after a tool side-effect."""

    def maybe_fail_before(self, operation: str) -> None: ...

    def maybe_fail_after(self, operation: str) -> None: ...


class NoOpFaultInjector:
    """Baseline injector that never injects faults."""

    def maybe_fail_before(self, operation: str) -> None:
        return None

    def maybe_fail_after(self, operation: str) -> None:
        return None


class RandomFailureInjector:
    """Fails before operation execution with a fixed probability."""

    def __init__(self, failure_rate: float, seed: int | None = None) -> None:
        if not 0.0 <= failure_rate <= 1.0:
            raise ValueError("failure_rate must be between 0.0 and 1.0")
        self.failure_rate = failure_rate
        self._rng = random.Random(seed)

    def maybe_fail_before(self, operation: str) -> None:
        if self._rng.random() < self.failure_rate:
            raise InjectedFailureError(f"Random failure injected before {operation}")

    def maybe_fail_after(self, operation: str) -> None:
        return None


class OutageInjector:
    """Fails all operations during a configured outage window."""

    def __init__(
        self,
        outage_duration_s: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        start_immediately: bool = True,
    ) -> None:
        if outage_duration_s < 0:
            raise ValueError("outage_duration_s must be non-negative")
        self.outage_duration_s = outage_duration_s
        self._clock = clock
        self._outage_start: float | None = self._clock() if start_immediately else None

    def trigger(self) -> None:
        """Start or restart the outage window."""
        self._outage_start = self._clock()

    def is_active(self) -> bool:
        if self._outage_start is None:
            return False
        return (self._clock() - self._outage_start) < self.outage_duration_s

    def maybe_fail_before(self, operation: str) -> None:
        if self.is_active():
            raise OutageError(f"Simulated outage active during {operation}")

    def maybe_fail_after(self, operation: str) -> None:
        return None


class LostReplyInjector:
    """Allows the operation to run, then raises LostReplyError to simulate a dropped response."""

    def __init__(self, failure_rate: float, seed: int | None = None) -> None:
        if not 0.0 <= failure_rate <= 1.0:
            raise ValueError("failure_rate must be between 0.0 and 1.0")
        self.failure_rate = failure_rate
        self._rng = random.Random(seed)

    def maybe_fail_before(self, operation: str) -> None:
        return None

    def maybe_fail_after(self, operation: str) -> None:
        if self._rng.random() < self.failure_rate:
            raise LostReplyError(f"Reply lost after {operation} succeeded")


class WorkerCrashInjector:
    """Simulates a worker crash right after the Nth operation completes."""

    def __init__(self, crash_on_call: int = 1) -> None:
        if crash_on_call < 1:
            raise ValueError("crash_on_call must be >= 1")
        self.crash_on_call = crash_on_call
        self._calls = 0

    def maybe_fail_before(self, operation: str) -> None:
        return None

    def maybe_fail_after(self, operation: str) -> None:
        self._calls += 1
        if self._calls == self.crash_on_call:
            raise SimulatedCrashError(f"Simulated worker crash after {operation}")
