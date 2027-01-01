"""One Redis client per process. Used for the cache, rate limits and the retailer throttle."""
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings

redis: Redis = Redis.from_url(get_settings().redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=5)
PREFIX = "sde:"

__all__ = ["PREFIX", "RedisError", "redis"]
