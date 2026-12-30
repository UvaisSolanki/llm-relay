"""Rate limiting with a token bucket in Redis."""

import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError

log = logging.getLogger("relay")

# The bucket holds `rpm` tokens and refills steadily. Each request takes one. Redis runs a script
# as one uninterrupted step, so two requests can't both take the last token.
TOKEN_BUCKET = """
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local capacity = tonumber(ARGV[1])
local rate = capacity / 60
local saved = redis.call('HMGET', KEYS[1], 'tokens', 'at')
local tokens = tonumber(saved[1]) or capacity
local at = tonumber(saved[2]) or now
tokens = math.min(capacity, tokens + math.max(0, now - at) * rate)
local allowed = tokens >= 1
if allowed then tokens = tokens - 1 end
redis.call('HSET', KEYS[1], 'tokens', tostring(tokens), 'at', string.format('%.6f', now))
redis.call('EXPIRE', KEYS[1], 120)
if allowed then return 0 end
return math.ceil((1 - tokens) / rate)
"""


async def seconds_to_wait(redis: Redis, key_id: str, rpm: int) -> int:
    """0 means go ahead."""
    try:
        return int(await redis.eval(TOKEN_BUCKET, 1, f"rate:{key_id}", rpm))
    except RedisError:
        # Let requests through: losing Redis shouldn't take the relay down, and the budget in
        # Postgres still limits spending.
        log.warning("rate limiter unavailable, allowing request")
        return 0
