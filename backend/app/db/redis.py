"""Async Redis client factory (SPEC §1, §14).

Redis backs the session store and rate limiting (later phases) and the ``/health`` probe
(now). ``get_redis`` returns a client from the configured URL; callers own its lifecycle
(``await client.aclose()`` when done) since a short-lived probe should not share a pool
with request handlers.
"""

from __future__ import annotations

from redis.asyncio import Redis

from app.core.config import settings


def get_redis() -> Redis:
    """Return an async Redis client for ``REDIS_URL``."""
    return Redis.from_url(settings.redis_url, decode_responses=True)
