"""End-to-end auth flow over the ASGI transport (SPEC §11, §13).

These hit the real router against the throwaway ``nibras_test`` database (rolled back per
test) with Redis faked. They cover the §15 auth acceptance surface: register → login →
authenticated request → role-guarded request as the wrong role → guest → logout → dead
session, plus cookie flags and CSRF enforcement.
"""

from __future__ import annotations

import pytest
from app.api.deps import require_role
from app.core.config import settings
from app.main import app
from app.models.user import UserRole
from fastapi import Depends
from httpx import AsyncClient

pytestmark = pytest.mark.db

_ACCOUNT = {
    "email": "Aisha@Example.com",
    "password": "correct-horse-8",
    "full_name": "Aisha Ali",
    "phone": "0912345678",
}


async def _register(client: AsyncClient) -> dict:
    resp = await client.post("/auth/register", json=_ACCOUNT)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_register_sets_httponly_samesite_cookie(auth_client: AsyncClient) -> None:
    resp = await auth_client.post("/auth/register", json=_ACCOUNT)
    assert resp.status_code == 201, resp.text

    body = resp.json()
    assert body["role"] == UserRole.customer.value
    assert body["email"] == "aisha@example.com"  # normalised to lower-case
    assert body["is_guest"] is False
    assert body["csrf_token"]

    set_cookie = resp.headers.get("set-cookie", "").lower()
    assert settings.session_cookie_name in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    assert "secure" not in set_cookie  # dev default: not HTTPS-only


async def test_secure_flag_set_when_configured(
    auth_client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "session_cookie_secure", True)
    resp = await auth_client.post("/auth/guest")
    assert "secure" in resp.headers.get("set-cookie", "").lower()


async def test_duplicate_email_is_conflict(auth_client: AsyncClient) -> None:
    await _register(auth_client)
    resp = await auth_client.post("/auth/register", json={**_ACCOUNT, "full_name": "Someone Else"})
    assert resp.status_code == 409
    assert resp.json()["detail"] == {"code": "auth.email_taken"}


async def test_login_wrong_password_rejected(auth_client: AsyncClient) -> None:
    await _register(auth_client)
    auth_client.cookies.clear()
    resp = await auth_client.post(
        "/auth/login", json={"email": _ACCOUNT["email"], "password": "wrong-password"}
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == {"code": "auth.invalid_credentials"}


async def test_login_success_returns_role_and_csrf(auth_client: AsyncClient) -> None:
    await _register(auth_client)
    auth_client.cookies.clear()
    resp = await auth_client.post(
        "/auth/login", json={"email": _ACCOUNT["email"], "password": _ACCOUNT["password"]}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["role"] == UserRole.customer.value
    assert body["csrf_token"]


async def test_me_reflects_authenticated_account(auth_client: AsyncClient) -> None:
    await _register(auth_client)
    resp = await auth_client.get("/auth/me")
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_guest"] is False
    assert body["email"] == "aisha@example.com"
    assert body["role"] == UserRole.customer.value


async def test_guest_session_without_account(auth_client: AsyncClient) -> None:
    resp = await auth_client.post("/auth/guest")
    assert resp.status_code == 200
    assert resp.json()["is_guest"] is True
    assert resp.json()["csrf_token"]

    me = await auth_client.get("/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["is_guest"] is True
    assert body["user_id"] is None
    assert body["role"] is None


async def test_logout_requires_csrf_then_kills_session(auth_client: AsyncClient) -> None:
    body = await _register(auth_client)

    # Without the CSRF header the state change is rejected.
    denied = await auth_client.post("/auth/logout")
    assert denied.status_code == 403
    assert denied.json()["detail"] == {"code": "auth.csrf_invalid"}

    ok = await auth_client.post(
        "/auth/logout", headers={settings.csrf_header_name: body["csrf_token"]}
    )
    assert ok.status_code == 204

    # The session no longer resolves.
    dead = await auth_client.get("/auth/me")
    assert dead.status_code == 401


async def test_role_guard_rejects_non_admin_over_http(auth_client: AsyncClient) -> None:
    # A logged-in customer must not reach an admin-guarded route. Mount a throwaway probe
    # that reuses the real guard (T6 ships the real admin routes).
    probe_path = "/_test/admin-only"

    @app.get(probe_path)
    async def _probe(_: object = Depends(require_role(UserRole.admin))) -> dict:
        return {"ok": True}

    try:
        await _register(auth_client)  # session is a customer
        resp = await auth_client.get(probe_path)
        assert resp.status_code == 403
        assert resp.json()["detail"] == {"code": "auth.forbidden"}
    finally:
        app.router.routes = [
            route for route in app.router.routes if getattr(route, "path", None) != probe_path
        ]
