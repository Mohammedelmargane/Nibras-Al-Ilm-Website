"""RBAC and CSRF guards (SPEC §11, §13.7). Guards called directly — no DB, no HTTP."""

from __future__ import annotations

import pytest
from app.api.deps import require_csrf, require_role
from app.core.config import settings
from app.core.session import SessionData
from app.models.user import UserRole
from fastapi import HTTPException


def _session(*, role: str | None = None, is_guest: bool = False, csrf: str = "tok") -> SessionData:
    return SessionData(
        user_id=None if is_guest else "u1",
        role=role,
        is_guest=is_guest,
        csrf_token=csrf,
    )


class _FakeRequest:
    def __init__(self, method: str, headers: dict[str, str] | None = None) -> None:
        self.method = method
        self.headers = headers or {}


async def test_require_role_allows_matching_role() -> None:
    guard = require_role(UserRole.admin)
    session = _session(role="admin")
    assert await guard(session=session) is session


async def test_require_role_rejects_wrong_role() -> None:
    guard = require_role(UserRole.admin)
    with pytest.raises(HTTPException) as exc:
        await guard(session=_session(role="customer"))
    assert exc.value.status_code == 403
    assert exc.value.detail == {"code": "auth.forbidden"}


async def test_require_role_rejects_guest() -> None:
    guard = require_role(UserRole.admin, UserRole.production_staff)
    with pytest.raises(HTTPException) as exc:
        await guard(session=_session(role=None, is_guest=True))
    assert exc.value.status_code == 403


async def test_require_role_rejects_no_session() -> None:
    guard = require_role(UserRole.admin)
    with pytest.raises(HTTPException) as exc:
        await guard(session=None)
    assert exc.value.status_code == 401
    assert exc.value.detail == {"code": "auth.not_authenticated"}


async def test_require_csrf_passes_on_matching_token() -> None:
    session = _session(csrf="abc")
    request = _FakeRequest("POST", {settings.csrf_header_name: "abc"})
    assert await require_csrf(request=request, session=session) is session


async def test_require_csrf_rejects_missing_or_wrong_token() -> None:
    session = _session(csrf="abc")
    request = _FakeRequest("POST", {settings.csrf_header_name: "wrong"})
    with pytest.raises(HTTPException) as exc:
        await require_csrf(request=request, session=session)
    assert exc.value.status_code == 403
    assert exc.value.detail == {"code": "auth.csrf_invalid"}


async def test_require_csrf_skips_safe_methods() -> None:
    session = _session(csrf="abc")
    request = _FakeRequest("GET", {})
    assert await require_csrf(request=request, session=session) is session
