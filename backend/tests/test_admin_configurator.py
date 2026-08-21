"""Admin configurator-inventory CRUD API over the ASGI transport (SPEC §11, §13.3, §13.6).

These exercise the admin write surface over the T1 configurator inventory against the throwaway
``nibras_test`` database (rolled back per test). Coverage: the RBAC + CSRF guard (unauthenticated /
wrong-role / missing-token); create→public-list loops for stoles and vinyl colours; update +
soft-delete (deactivate) removing a row from the T3 public read API (the §11/§15 proof); and font
upload validated by magic bytes with only a URL + hash persisted (never base64, §13.3/§13.6),
including the duplicate-family conflict.

An admin session is established by inserting a ``role=admin`` user directly and logging in over
HTTP, exactly as ``test_admin_products`` does.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.config import settings
from app.core.security import hash_password
from app.models.configurator import VinylFinish
from app.models.user import User, UserRole
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db

# A minimal WOFF2 magic-byte header — enough for the content sniffer (§13.6).
_WOFF2_BYTES = b"wOF2" + b"\x00" * 60


def _files_under(root: Path, pattern: str = "*") -> list[Path]:
    """Sync filesystem scan (kept out of the async test bodies for ASYNC240)."""
    return [p for p in root.rglob(pattern) if p.is_file()]


async def _login_admin(db: AsyncSession, client: AsyncClient) -> dict[str, str]:
    """Create an admin, log in, and return the CSRF header dict (cookie set on ``client``)."""
    admin = User(
        email="admin@nibras.test",
        full_name="Admin",
        phone=None,
        password_hash=hash_password("admin-pw-123"),
        role=UserRole.admin,
        is_active=True,
    )
    db.add(admin)
    await db.commit()

    resp = await client.post(
        "/auth/login", json={"email": "admin@nibras.test", "password": "admin-pw-123"}
    )
    assert resp.status_code == 200, resp.text
    return {settings.csrf_header_name: resp.json()["csrf_token"]}


def _stole_payload(**overrides: object) -> dict:
    payload = {
        "name_ar": "زمردي",
        "name_en": "Emerald",
        "hex": "#0B6E4F",
        "fabric_type": "polyester",
        "allowed_methods": ["sublimation", "vinyl"],
        "print_area_width_mm": 250,
        "print_area_height_mm": 1600,
        "base_price": 120_000,
        "stock_qty": 30,
    }
    payload.update(overrides)
    return payload


def _vinyl_payload(**overrides: object) -> dict:
    payload = {
        "name_ar": "أزرق",
        "name_en": "Blue",
        "hex": "#1D3B8B",
        "finish": VinylFinish.standard.value,
        "price_per_press": 5_000,
        "stock_length_mm": 20_000,
    }
    payload.update(overrides)
    return payload


# --- Guards -----------------------------------------------------------------


async def test_create_requires_authentication(auth_client: AsyncClient) -> None:
    resp = await auth_client.post("/admin/configurator/stoles", json=_stole_payload())
    assert resp.status_code == 401
    assert resp.json()["detail"] == {"code": "auth.not_authenticated"}


async def test_create_rejects_non_admin(auth_client: AsyncClient) -> None:
    reg = await auth_client.post(
        "/auth/register",
        json={"email": "c@nibras.test", "password": "customer-pw", "full_name": "Cust"},
    )
    assert reg.status_code == 201, reg.text
    headers = {settings.csrf_header_name: reg.json()["csrf_token"]}
    resp = await auth_client.post(
        "/admin/configurator/stoles", json=_stole_payload(), headers=headers
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "auth.forbidden"}


async def test_create_rejects_missing_csrf(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    await _login_admin(db_session, auth_client)  # cookie set, but we omit the CSRF header
    resp = await auth_client.post("/admin/configurator/stoles", json=_stole_payload())
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "auth.csrf_invalid"}


# --- Stoles -----------------------------------------------------------------


async def test_stole_create_appears_in_public_list(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)

    resp = await auth_client.post(
        "/admin/configurator/stoles", json=_stole_payload(), headers=headers
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name_en"] == "Emerald" and body["allowed_methods"] == ["sublimation", "vinyl"]
    assert body["base_price"] == 120_000 and body["is_active"] is True

    # The core §15 loop: an active stole created by admin shows on the public list — no code change.
    public = await auth_client.get("/configurator/stoles?locale=en")
    assert public.status_code == 200, public.text
    assert "Emerald" in [s["name"] for s in public.json()["stoles"]]


async def test_stole_update_and_deactivate_removes_from_public(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)
    stole_id = (
        await auth_client.post("/admin/configurator/stoles", json=_stole_payload(), headers=headers)
    ).json()["id"]

    patched = await auth_client.patch(
        f"/admin/configurator/stoles/{stole_id}",
        json={"base_price": 130_000, "allowed_methods": ["vinyl"]},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["base_price"] == 130_000
    assert patched.json()["allowed_methods"] == ["vinyl"]
    assert patched.json()["name_en"] == "Emerald"  # untouched field preserved

    # Deactivate → drops out of the public (active-only) list but stays in the admin list.
    deleted = await auth_client.delete(f"/admin/configurator/stoles/{stole_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["is_active"] is False

    public = await auth_client.get("/configurator/stoles?locale=en")
    assert "Emerald" not in [s["name"] for s in public.json()["stoles"]]
    admin_list = await auth_client.get("/admin/configurator/stoles", headers=headers)
    assert stole_id in [s["id"] for s in admin_list.json()]


async def test_stole_get_unknown_id(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    headers = await _login_admin(db_session, auth_client)
    resp = await auth_client.get("/admin/configurator/stoles/999999", headers=headers)
    assert resp.status_code == 404
    assert resp.json()["detail"] == {"code": "admin.stole_not_found"}


# --- Vinyl colours ----------------------------------------------------------


async def test_vinyl_create_update_and_deactivate(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)

    created = await auth_client.post(
        "/admin/configurator/vinyl-colors", json=_vinyl_payload(), headers=headers
    )
    assert created.status_code == 201, created.text
    color_id = created.json()["id"]
    assert created.json()["stock_length_mm"] == 20_000

    public = await auth_client.get("/configurator/vinyl-colors?locale=en")
    assert "Blue" in [c["name"] for c in public.json()["colors"]]

    patched = await auth_client.patch(
        f"/admin/configurator/vinyl-colors/{color_id}",
        json={"stock_length_mm": 0},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["stock_length_mm"] == 0  # still active, just out of stock

    deleted = await auth_client.delete(
        f"/admin/configurator/vinyl-colors/{color_id}", headers=headers
    )
    assert deleted.status_code == 200 and deleted.json()["is_active"] is False
    public_after = await auth_client.get("/configurator/vinyl-colors?locale=en")
    assert "Blue" not in [c["name"] for c in public_after.json()["colors"]]


# --- Fonts ------------------------------------------------------------------


async def test_font_upload_persists_url_and_hash_not_base64(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    headers = await _login_admin(db_session, auth_client)

    resp = await auth_client.post(
        "/admin/configurator/fonts",
        files={"file": ("kufi.woff2", _WOFF2_BYTES, "font/woff2")},
        data={
            "family_name": "Reem Kufi",
            "supports_arabic": "true",
            "google_font_name": "Reem Kufi",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["family_name"] == "Reem Kufi" and body["supports_arabic"] is True
    # §13.3: a URL is persisted, never base64; §5.8: the binary hash is recorded.
    assert body["file_path"].startswith("http") and not body["file_path"].startswith("data:")
    assert len(body["file_sha256"]) == 64
    # The bytes actually landed in storage under the temp root.
    assert _files_under(tmp_path, "*.woff2"), "uploaded font not written to storage"

    # It reaches the public font list (Arabic-supporting → included in the §5.7 filter).
    public = await auth_client.get("/configurator/fonts?supports_arabic=true")
    assert "Reem Kufi" in [f["family_name"] for f in public.json()]


async def test_font_upload_rejects_bad_magic(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    headers = await _login_admin(db_session, auth_client)

    # A .woff2 filename carrying non-font bytes — validated by content, not extension (§13.6).
    resp = await auth_client.post(
        "/admin/configurator/fonts",
        files={"file": ("fake.woff2", b"this is not a font", "font/woff2")},
        data={"family_name": "Fake"},
        headers=headers,
    )
    assert resp.status_code == 415
    assert resp.json()["detail"] == {"code": "admin.unsupported_font_type"}
    assert not _files_under(tmp_path), "rejected upload must not touch storage"


async def test_font_upload_duplicate_family_conflicts(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    headers = await _login_admin(db_session, auth_client)

    first = await auth_client.post(
        "/admin/configurator/fonts",
        files={"file": ("a.woff2", _WOFF2_BYTES, "font/woff2")},
        data={"family_name": "Lalezar"},
        headers=headers,
    )
    assert first.status_code == 201
    dup = await auth_client.post(
        "/admin/configurator/fonts",
        files={"file": ("b.woff2", _WOFF2_BYTES, "font/woff2")},
        data={"family_name": "Lalezar"},
        headers=headers,
    )
    assert dup.status_code == 409
    assert dup.json()["detail"] == {"code": "admin.font_family_taken"}
    # The rejected create must not leave an orphan object — only the first font's file remains.
    assert len(_files_under(tmp_path, "*.woff2")) == 1
