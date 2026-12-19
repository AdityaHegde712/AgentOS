"""Redis token-bucket rate limiter, one bucket per ``quota:{tenant_id}:{tool_name}``."""

from __future__ import annotations

from redis.asyncio import Redis

# KEYS[1]=bucket  ARGV[1]=capacity ARGV[2]=refill/sec ARGV[3]=tokens wanted
# Uses Redis TIME so all workers share one clock. Returns {allowed, retry_after_ms}.
_LUA = """
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local want = tonumber(ARGV[3])
local data = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts = tonumber(data[2])
if tokens == nil then
  tokens = capacity
  ts = now
end
tokens = math.min(capacity, tokens + (now - ts) * rate / 1000)
local allowed = 0
local retry_ms = 0
if tokens >= want then
  tokens = tokens - want
  allowed = 1
else
  retry_ms = math.ceil((want - tokens) * 1000 / rate)
end
redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'ts', now)
redis.call('PEXPIRE', KEYS[1], math.ceil(capacity / rate * 1000) + 1000)
return {allowed, retry_ms}
"""


class RedisTokenBucket:
    def __init__(self, redis: Redis, capacity: int = 10, refill_per_second: float = 10.0) -> None:
        if capacity < 1 or refill_per_second <= 0:
            raise ValueError("capacity must be >= 1 and refill_per_second > 0")
        self._redis = redis
        self._capacity = capacity
        self._rate = refill_per_second
        self._script = redis.register_script(_LUA)

    async def acquire(
        self, tenant_id: str, tool_name: str, tokens: int = 1
    ) -> tuple[bool, float]:
        """Try to take ``tokens``. Returns ``(allowed, retry_after_seconds)``."""
        if tokens < 1 or tokens > self._capacity:
            raise ValueError(f"tokens must be in [1, {self._capacity}]")
        allowed, retry_ms = await self._script(
            keys=[f"quota:{tenant_id}:{tool_name}"],
            args=[self._capacity, self._rate, tokens],
        )
        return bool(allowed), retry_ms / 1000
