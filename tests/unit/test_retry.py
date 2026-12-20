"""Unit tests for bounded exponential backoff and jitter retries."""

import random

import pytest

from agentos.core.retry import RetryPolicy, retry_async


def test_retry_policy_delay_bounds() -> None:
    policy = RetryPolicy(max_attempts=4, base_delay_s=1.0, max_delay_s=4.0, jitter=False)
    assert policy.compute_delay(1) == 1.0
    assert policy.compute_delay(2) == 2.0
    assert policy.compute_delay(3) == 4.0
    assert policy.compute_delay(4) == 4.0

    jitter_policy = RetryPolicy(max_attempts=3, base_delay_s=1.0, max_delay_s=8.0, jitter=True)
    delay = jitter_policy.compute_delay(2, rng=random.Random(42))
    assert 0.0 <= delay <= 2.0

    immediate_policy = RetryPolicy(immediate=True)
    assert immediate_policy.compute_delay(2) == 0.0


async def test_retry_async_succeeds_after_transient_failures() -> None:
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RuntimeError("transient")
        return "ok"

    policy = RetryPolicy(max_attempts=4, base_delay_s=0.5, jitter=False)
    result = await retry_async(flaky, policy=policy, sleep_fn=fake_sleep)

    assert result == "ok"
    assert attempts == 3
    assert sleeps == [0.5, 1.0]


async def test_retry_async_raises_after_exhausting_attempts() -> None:
    async def noop_sleep(_: float) -> None:
        return None

    async def always_fail() -> str:
        raise RuntimeError("down")

    policy = RetryPolicy(max_attempts=2, immediate=True)
    with pytest.raises(RuntimeError, match="down"):
        await retry_async(always_fail, policy=policy, sleep_fn=noop_sleep)
