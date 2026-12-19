import asyncio
import socket
import uuid

import pytest
from redis.asyncio import Redis

from agentos.core.quotas import RedisTokenBucket


@pytest.fixture
async def redis():
    try:
        socket.create_connection(("localhost", 6379), timeout=1).close()
    except OSError:
        pytest.skip("redis not running")
    r = Redis.from_url("redis://localhost:6379/0")
    yield r
    await r.aclose()


def _tenant() -> str:
    return f"t-{uuid.uuid4().hex[:8]}"


async def test_exhaustion_then_retry_after(redis):
    bucket = RedisTokenBucket(redis, capacity=3, refill_per_second=1)
    t = _tenant()
    for _ in range(3):
        assert (await bucket.acquire(t, "refund"))[0] is True
    allowed, retry = await bucket.acquire(t, "refund")
    assert allowed is False
    assert 0 < retry <= 1.0


async def test_refill_over_time(redis):
    bucket = RedisTokenBucket(redis, capacity=2, refill_per_second=20)
    t = _tenant()
    await bucket.acquire(t, "x", 2)
    assert (await bucket.acquire(t, "x"))[0] is False
    await asyncio.sleep(0.2)
    assert (await bucket.acquire(t, "x"))[0] is True


async def test_buckets_isolated_per_tenant_and_tool(redis):
    bucket = RedisTokenBucket(redis, capacity=1, refill_per_second=0.1)
    a, b = _tenant(), _tenant()
    assert (await bucket.acquire(a, "refund"))[0] is True
    assert (await bucket.acquire(a, "refund"))[0] is False
    assert (await bucket.acquire(a, "send_email"))[0] is True
    assert (await bucket.acquire(b, "refund"))[0] is True


async def test_concurrent_acquires_never_oversubscribe(redis):
    bucket = RedisTokenBucket(redis, capacity=5, refill_per_second=0.01)
    t = _tenant()
    results = await asyncio.gather(*(bucket.acquire(t, "x") for _ in range(20)))
    assert sum(ok for ok, _ in results) == 5


async def test_rejects_invalid_token_count(redis):
    bucket = RedisTokenBucket(redis, capacity=2)
    with pytest.raises(ValueError):
        await bucket.acquire(_tenant(), "x", 3)
