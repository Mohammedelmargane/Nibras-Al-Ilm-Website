"""Auth dependencies and route guards (SPEC §11, §13.7).

Session resolution, RBAC (``require_role``) and CSRF (``require_csrf``) live here so routers
declare intent (``Depends(require_role(UserRole.admin))``) without repeating the mechanics.

Errors are raised as ``HTTPException`` whose ``detail`` is a stable ``{"code": …}`` — a
machine key the client resolves to a localized message (no user-facing literals in code).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis

from app.core.config import settings
from app.core.session import SessionData, SessionStore
from app.db.redis import get_redis

# HTTP methods that mutate state and therefore require a CSRF token (SPEC §13.7).
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


async def get_redis_client() -> AsyncIterator[Redis]:
    """Yield a per-request Redis client and close it afterwards.

    A single injection point for handlers that talk to Redis directly (e.g. the pricing cache
    and quote rate-limiter). Tests override this once to route both through ``fakeredis``.
    """
    client = get_redis()
    try:
        yield client
    finally:
        await client.aclose()


async def get_session_store() -> AsyncIterator[SessionStore]:
    """Yield a :class:`SessionStore` and close its Redis client afterwards."""
    client = get_redis()
    try:
        yield SessionStore(client)
    finally:
        await client.aclose()


async def get_current_session(
    request: Request,
    store: SessionStore = Depends(get_session_store),
) -> SessionData | None:
    """Resolve the session from the cookie, or ``None`` when there is none/expired."""
    session_id = request.cookies.get(settings.session_cookie_name)
    if not session_id:
        return None
    return await store.get(session_id)


async def get_current_session_required(
    session: SessionData | None = Depends(get_current_session),
) -> SessionData:
    """Like :func:`get_current_session` but 401s when there is no session."""
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "auth.not_authenticated"},
        )
    return session


def require_role(
    *roles: object,
) -> Callable[[SessionData | None], Awaitable[SessionData]]:
    """Return a dependency that requires an authenticated session in one of ``roles``.

    Guests (no account) never satisfy a role guard. ``roles`` are ``UserRole`` members; their
    ``.value`` strings are compared against the session's stored role.
    """
    allowed = {getattr(role, "value", role) for role in roles}

    async def _guard(
        session: SessionData | None = Depends(get_current_session),
    ) -> SessionData:
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "auth.not_authenticated"},
            )
        if session.is_guest or session.role is None or session.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "auth.forbidden"},
            )
        return session

    return _guard


async def require_csrf(
    request: Request,
    session: SessionData = Depends(get_current_session_required),
) -> SessionData:
    """Enforce the CSRF token on state-changing, session-cookie routes (SPEC §13.7).

    Safe methods pass through; unsafe methods must carry the session's CSRF token in the
    configured header.
    """
    if request.method not in _UNSAFE_METHODS:
        return session
    supplied = request.headers.get(settings.csrf_header_name)
    if not supplied or supplied != session.csrf_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "auth.csrf_invalid"},
        )
    return session
