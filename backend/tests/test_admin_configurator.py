"""Admin configurator-inventory CRUD API over the ASGI transport (SPEC §11, §13.3, §13.6).

These exercise the admin write surface over the T1 configurator inventory against the throwaway
``nibras_test`` database (rolled back per test). Coverage: the RBAC + CSRF guard (unauthenticated /
wrong-role / missing-token); create→public-list loops for stoles and vinyl colours; update +
soft-delete (deactivate) removing a row from the T3 public read API (the §11/§15 proof); and font
upload validated by magic bytes with only a URL + hash persisted (never base64, §13.3/§13.6),
including the duplicate-family conflict; and clip-art upload, where the SVG is sanitised to
geometry and the document itself is discarded (§13.6, Rule 1).

An admin session is established by inserting a ``role=admin`` user directly and logging in over
HTTP, exactly as ``test_admin_products`` does.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.config import settings
from app.core.security import hash_password
from app.models.configurator import StoleStyle, VinylFinish
from app.models.user import User, UserRole
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib.path import parse_path
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, three_place_style, uniform_style

pytestmark = pytest.mark.db

# A minimal WOFF2 magic-byte header — enough for the content sniffer (§13.6).
_WOFF2_BYTES = b"wOF2" + b"\x00" * 60


def _clip_art_svg(*, extra: str = "") -> bytes:
    """A small two-contour mark, optionally carrying something the sanitiser must refuse."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 96">'
        f'{extra}<path d="M0 30 L60 4 L120 30 L60 56 Z"/><circle cx="60" cy="76" r="12"/></svg>'
    ).encode()


def _files_under(root: Path, pattern: str = "*") -> list[Path]:
    """Sync filesystem scan (kept out of the async test bodies for ASYNC240)."""
    return [p for p in root.rglob(pattern) if p.is_file()]


async def _seed_style(db: AsyncSession, code: str = "ADMIN_STD") -> int:
    """A style for the payload to name — a stole is a pair, so it cannot exist without one."""
    style = await db.scalar(select(StoleStyle).where(StoleStyle.code == code))
    if style is None:
        style = uniform_style(code, panel_count=2)
        db.add(style)
        await db.flush()
    return style.id


async def _seed_colour(db: AsyncSession, name_en: str = "Emerald") -> int:
    """The other half of the pair."""
    fabric = colour(name_en, hex_="#0B6E4F")
    db.add(fabric)
    await db.flush()
    return fabric.id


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
    """One cell of the style x colour matrix. Both dimension ids are filled in per test."""
    payload = {
        "stole_colour_id": 0,
        "stole_style_id": 0,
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
    style_id = await _seed_style(db_session)
    colour_id = await _seed_colour(db_session)

    resp = await auth_client.post(
        "/admin/configurator/stoles",
        json=_stole_payload(stole_style_id=style_id, stole_colour_id=colour_id),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert (body["stole_colour_id"], body["stole_style_id"]) == (colour_id, style_id)
    assert body["base_price"] == 120_000 and body["is_active"] is True

    # The core §15 loop: an active offering created by admin shows on the public list — no code
    # change. Its colour appears once, however many cuts it is later offered in.
    public = await auth_client.get("/configurator/stoles?locale=en")
    assert public.status_code == 200, public.text
    assert "Emerald" in [c["name"] for c in public.json()["colours"]]
    assert (colour_id, style_id) in {
        (p["colour_id"], p["style_id"]) for p in public.json()["stoles"]
    }


async def test_stole_update_and_deactivate_removes_from_public(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)
    style_id = await _seed_style(db_session)
    colour_id = await _seed_colour(db_session)
    stole_id = (
        await auth_client.post(
            "/admin/configurator/stoles",
            json=_stole_payload(stole_style_id=style_id, stole_colour_id=colour_id),
            headers=headers,
        )
    ).json()["id"]

    # Re-pricing one cell of the matrix; `allowed_methods` is a fabric fact and lives on the
    # colour now, so it is not a field of the pair.
    patched = await auth_client.patch(
        f"/admin/configurator/stoles/{stole_id}",
        json={"base_price": 130_000},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["base_price"] == 130_000
    assert patched.json()["stole_colour_id"] == colour_id  # untouched field preserved

    # Deactivate → drops out of the public (active-only) list but stays in the admin list.
    deleted = await auth_client.delete(f"/admin/configurator/stoles/{stole_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["is_active"] is False

    public = await auth_client.get("/configurator/stoles?locale=en")
    assert public.json()["stoles"] == []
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


# --- Clip art ---------------------------------------------------------------


async def test_clip_art_upload_stores_normalised_geometry_only(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    headers = await _login_admin(db_session, auth_client)

    resp = await auth_client.post(
        "/admin/configurator/clip-art",
        files={"file": ("cap.svg", _clip_art_svg(), "image/svg+xml")},
        data={"name_ar": "قبعة", "name_en": "Cap", "category": "graduation"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert (body["name_ar"], body["name_en"]) == ("قبعة", "Cap")  # bilingual round-trip (§12)
    assert body["category"] == "graduation" and body["is_active"] is True

    # What is persisted is *geometry*, not the uploaded document: a path in millimetres whose
    # bounding box starts at the origin, re-read from the stored string itself (CONVENTIONS §7).
    pen = BoundsPen(None)
    parse_path(body["svg_path"], pen)
    x_min, y_min, x_max, y_max = pen.bounds
    # To the emitted path's own 3-decimal precision (see tests/test_svgclipart.py).
    assert (x_min, y_min) == pytest.approx((0.0, 0.0), abs=1e-3)
    assert x_max <= body["view_width_mm"] + 1e-3 and y_max <= body["view_height_mm"] + 1e-3
    assert len(body["content_sha256"]) == 64
    # The upload itself is discarded — nothing unsanitised is ever stored or servable.
    assert not _files_under(tmp_path), "the uploaded SVG must not be written to storage"


async def test_clip_art_upload_rejects_script(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)
    hostile = _clip_art_svg(extra="<script>fetch('http://evil.example')</script>")

    resp = await auth_client.post(
        "/admin/configurator/clip-art",
        files={"file": ("cap.svg", hostile, "image/svg+xml")},
        data={"name_ar": "قبعة", "name_en": "Hostile", "category": "graduation"},
        headers=headers,
    )
    assert resp.status_code == 422
    # A code per cause: the admin is told what to fix, never silently stripped (§13.1).
    assert resp.json()["detail"] == {"code": "admin.clip_art_active_content"}

    listed = await auth_client.get("/admin/configurator/clip-art", headers=headers)
    assert "Hostile" not in [c["name_en"] for c in listed.json()]


async def test_clip_art_upload_rejects_remote_image(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)
    remote = b'<svg xmlns="http://www.w3.org/2000/svg"><image href="http://e.test/x.png"/></svg>'

    resp = await auth_client.post(
        "/admin/configurator/clip-art",
        files={"file": ("mark.svg", remote, "image/svg+xml")},
        data={"name_ar": "علامة", "name_en": "Remote", "category": "graduation"},
        headers=headers,
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == {"code": "admin.clip_art_external_reference"}


async def test_clip_art_upload_rejects_non_svg_by_content(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)
    # A .svg filename carrying something else — validated by content, not extension (§13.6).
    resp = await auth_client.post(
        "/admin/configurator/clip-art",
        files={"file": ("mark.svg", b"\x89PNG\r\n\x1a\n not an svg", "image/svg+xml")},
        data={"name_ar": "علامة", "name_en": "Fake", "category": "graduation"},
        headers=headers,
    )
    assert resp.status_code == 415
    assert resp.json()["detail"] == {"code": "admin.clip_art_not_svg"}


async def test_clip_art_update_and_deactivate(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)
    created = await auth_client.post(
        "/admin/configurator/clip-art",
        files={"file": ("cap.svg", _clip_art_svg(), "image/svg+xml")},
        data={"name_ar": "قبعة", "name_en": "Cap", "category": "graduation"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    mark = created.json()

    patched = await auth_client.patch(
        f"/admin/configurator/clip-art/{mark['id']}",
        json={"name_ar": "قبعة التخرج", "category": "ceremony"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name_ar"] == "قبعة التخرج"
    assert patched.json()["category"] == "ceremony"
    assert patched.json()["name_en"] == "Cap"  # untouched field preserved
    # Geometry is derived from the upload, so a metadata PATCH cannot disturb it.
    assert patched.json()["svg_path"] == mark["svg_path"]
    assert patched.json()["content_sha256"] == mark["content_sha256"]

    # Soft-delete only: a frozen order's design resolves its mark by id (phase-5 Q3), so the row
    # must survive deactivation.
    deleted = await auth_client.delete(
        f"/admin/configurator/clip-art/{mark['id']}", headers=headers
    )
    assert deleted.status_code == 200 and deleted.json()["is_active"] is False
    admin_list = await auth_client.get("/admin/configurator/clip-art", headers=headers)
    assert mark["id"] in [c["id"] for c in admin_list.json()]


async def test_clip_art_get_unknown_id(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    headers = await _login_admin(db_session, auth_client)
    resp = await auth_client.get("/admin/configurator/clip-art/999999", headers=headers)
    assert resp.status_code == 404
    assert resp.json()["detail"] == {"code": "admin.clip_art_not_found"}


async def test_clip_art_create_requires_admin(auth_client: AsyncClient) -> None:
    resp = await auth_client.post(
        "/admin/configurator/clip-art",
        files={"file": ("cap.svg", _clip_art_svg(), "image/svg+xml")},
        data={"name_ar": "قبعة", "name_en": "Cap", "category": "graduation"},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == {"code": "auth.not_authenticated"}


async def test_clip_art_added_at_runtime_needs_no_code_change(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """Rule 4, stated as a test: a new mark is a row.

    The seeded categories and names are data; a category this codebase has never heard of is
    accepted and read back unchanged, so the shop's library is not a list somebody maintains in
    Python.
    """
    headers = await _login_admin(db_session, auth_client)
    created = await auth_client.post(
        "/admin/configurator/clip-art",
        files={"file": ("crest.svg", _clip_art_svg(), "image/svg+xml")},
        data={"name_ar": "شعار الكلية", "name_en": "Faculty Crest", "category": "faculty-crests"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["category"] == "faculty-crests"

    fetched = await auth_client.get(
        f"/admin/configurator/clip-art/{created.json()['id']}", headers=headers
    )
    assert fetched.json()["name_ar"] == "شعار الكلية"


async def test_a_stole_is_offered_in_a_style_and_the_public_list_carries_its_panels(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """A stole names its cut; the geometry the editor lays out comes from that style's panels.

    Rule 4 in its strongest form: offering the same colour as a three-place stole is a row, not a
    deploy — and the public list gains the back panel with no code change.
    """
    headers = await _login_admin(db_session, auth_client)
    standard = uniform_style("STD", panel_count=2)
    three = three_place_style()
    db_session.add_all([standard, three])
    await db_session.flush()
    colour_id = await _seed_colour(db_session)

    created = await auth_client.post(
        "/admin/configurator/stoles",
        json=_stole_payload(stole_style_id=three.id, stole_colour_id=colour_id),
        headers=headers,
    )
    assert created.status_code == 201, created.text

    public = (await auth_client.get("/configurator/stoles?locale=en")).json()
    style = next(s for s in public["styles"] if s["code"] == "THREE_PLACE")
    assert [p["role"] for p in style["panels"]] == ["LEFT", "RIGHT", "BACK"]
    back = style["panels"][2]
    assert (back["print_area_width_mm"], back["print_area_height_mm"]) == (450, 450)
    assert back["line_policy"] == "MULTI_LINE_WRAP" and back["default_align"] == "center"

    # Offering the same colour in a second cut is another row, at its own price — and the colour
    # is still one swatch.
    second = await auth_client.post(
        "/admin/configurator/stoles",
        json=_stole_payload(
            stole_style_id=standard.id, stole_colour_id=colour_id, base_price=99_000
        ),
        headers=headers,
    )
    assert second.status_code == 201, second.text

    public = (await auth_client.get("/configurator/stoles?locale=en")).json()
    assert len([c for c in public["colours"] if c["id"] == colour_id]) == 1
    prices = sorted(p["base_price"] for p in public["stoles"] if p["colour_id"] == colour_id)
    assert prices == [99_000, 120_000]
