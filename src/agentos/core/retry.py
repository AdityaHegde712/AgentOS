"""Bounded retry policies with exponential backoff and full jitter."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    """Configuration for bounded step retries."""

    max_attempts: int = 3
    base_delay_s: float = 0.5
    max_delay_s: float = 16.0
    jitter: bool = True
    immediate: bool = False

    def compute_delay(self, attempt: int, rng: random.Random | None = None) -> float:
        """Return sleep duration in seconds before retrying a failed attempt (1-indexed)."""
        if attempt < 1:
            raise ValueError("attempt must be >= 1")
        if self.immediate:
            return 0.0
        exp_delay = min(self.base_delay_s * (2 ** (attempt - 1)), self.max_delay_s)
        if not self.jitter:
            return exp_delay
        generator = rng or random
        return generator.uniform(0.0, exp_delay)


async def retry_async[T](
    operation: Callable[[], Awaitable[T]],
    *,
    policy: RetryPolicy,
    retryable: tuple[type[BaseException], ...] = (Exception,),
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: random.Random | None = None,
    on_retry: Callable[[int, BaseException, float], None] | None = None,
) -> T:
    """Execute an async operation with bounded retries according to RetryPolicy."""
    if policy.max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")

    last_exc: BaseException | None = None
    for attempt in range(1, policy.max_attempts + 1):
        try:
            return await operation()
        except retryable as exc:
            last_exc = exc
            if attempt >= policy.max_attempts:
                break
            delay = policy.compute_delay(attempt, rng=rng)
            if on_retry is not None:
                on_retry(attempt, exc, delay)
            if delay > 0:
                await sleep_fn(delay)

    assert last_exc is not None
    raise last_exc
