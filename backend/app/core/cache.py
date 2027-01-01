"""Redis cache and atomic counters, shared by every API and worker process."""
import json
import logging
from datetime import timedelta
from typing import Any

from app.core.errors import AppError
from app.core.redis import PREFIX, RedisError, redis

log = logging.getLogger("cache")
# INCR and the expiry must happen together, or a crash between them would block a visitor for ever.
_COUNT = "local n = redis.call('INCR', KEYS[1]) if n == 1 then redis.call('PEXPIRE', KEYS[1], ARGV[1]) end return n"


async def cache_get(key: str) -> dict[str, Any] | None:
    """A broken cache is a miss, never an error for the user."""
    try:
        v = await redis.get(PREFIX + key)
        return json.loads(v) if v else None
    except (RedisError, ValueError) as e:
        log.warning("cache read failed: %s", type(e).__name__)
        return None


async def cache_set(key: str, value: dict[str, Any], ttl: timedelta) -> None:
    try:
        await redis.set(PREFIX + key, json.dumps(value), ex=max(1, int(ttl.total_seconds())))
    except RedisError as e:
        log.warning("cache write failed: %s", type(e).__name__)


async def rate_limit(key: str, limit: int, window: timedelta) -> None:
    """Fixed-window counter. Without Redis no job could run either, so say so instead of skipping the limit."""
    try:
        used = int(await redis.eval(_COUNT, 1, f"{PREFIX}rl:{key}", int(window.total_seconds() * 1000)))
    except RedisError as e:
        log.error("rate limit failed: %s", type(e).__name__)
        raise AppError("unavailable", "The service is not available right now. Please try again in a minute.", 503) from e
    if used > limit:
        raise AppError("rate_limited", "Too many requests. Please wait a moment and try again.", 429)
