"""Minimal Redis-backed rate limiter (SPEC §13.4).

A **fixed-window counter**: the first hit in a window sets the key and its expiry; each hit
increments it; once the count passes ``limit`` the window is exhausted until it expires. This is
atomic (``INCR`` is atomic, and only the first caller sets the TTL) and dependency-free — it needs
no Lua and runs under ``fakeredis`` in tests. A smoother token-bucket is Phase-7 hardening.

Reusable: Phase 2 applies it to the public ``POST /pricing/quote`` (unauthenticated + cheap to
abuse); later phases can reuse it for design saves, uploads and the shared-link form (§13.4).
"""

from __future__ import annotations

from redis.asyncio import Redis


class RateLimiter:
    """Fixed-window request counter over Redis."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def hit(self, key: str, *, limit: int, window_seconds: int) -> bool:
        """Record one hit against ``key``; return ``True`` while within ``limit``.

        The first hit in a fresh window sets the expiry, so the window slides forward
        ``window_seconds`` from that first request and the counter resets when it lapses.
        """
        count = await self._redis.incr(key)
        if count == 1:
            await self._redis.expire(key, window_seconds)
        return count <= limit
