"""Redis-backed server session store with CSRF (SPEC §13.7, decision Q1).

Sessions live server-side in Redis; the client only holds an opaque session id in an
httpOnly cookie (no JWT). Each session carries a CSRF token that state-changing,
session-cookie routes must echo back (see ``app.api.deps.require_csrf``).

The store takes its Redis client by injection so it can be driven by a fake in tests.
"""

from __future__ import annotations

from pydantic import BaseModel
from redis.asyncio import Redis

from app.core.config import settings
from app.core.security import generate_csrf_token, generate_session_id

_KEY_PREFIX = "session:"


class SessionData(BaseModel):
    """The server-side session record. A guest has no ``user_id`` and no ``role``."""

    user_id: str | None = None
    role: str | None = None
    is_guest: bool = False
    csrf_token: str


def _key(session_id: str) -> str:
    return f"{_KEY_PREFIX}{session_id}"


class SessionStore:
    """CRUD over sessions stored as JSON in Redis, TTL from settings."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def create(
        self,
        *,
        user_id: str | None,
        role: str | None,
        is_guest: bool,
    ) -> tuple[str, SessionData]:
        """Mint a new session (+ CSRF token) and persist it with the configured TTL."""
        session_id = generate_session_id()
        data = SessionData(
            user_id=user_id,
            role=role,
            is_guest=is_guest,
            csrf_token=generate_csrf_token(),
        )
        await self._redis.set(
            _key(session_id),
            data.model_dump_json(),
            ex=settings.session_ttl_seconds,
        )
        return session_id, data

    async def get(self, session_id: str) -> SessionData | None:
        """Return the session, or ``None`` if it is absent or expired."""
        raw = await self._redis.get(_key(session_id))
        if raw is None:
            return None
        return SessionData.model_validate_json(raw)

    async def delete(self, session_id: str) -> None:
        """Remove a session (logout). No error if it is already gone."""
        await self._redis.delete(_key(session_id))
