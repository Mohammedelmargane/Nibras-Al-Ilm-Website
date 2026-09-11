"""Admin configurator-inventory CRUD API over the ASGI transport (SPEC §11, §13.3, §13.6).

These exercise the admin write surface over the T1 configurator inventory against the throwaway
``nibras_test`` database (rolled back per test). Coverage: the RBAC + CSRF guard (unauthenticated /
wrong-role / missing-token); create→public-list loops for stoles and vinyl colours; update +
soft-delete (deactivate) removing a row from the T3 public read API (the §11/§15 proof); **a stole's
two dimensions** (phase-7 T13) — a new fabric colour and a genuinely new *cut* reaching the
storefront through the API alone, the panel-geometry rules that keep a style pressable, and the
Q14/D24 freeze that stops a style's panels moving once a design is placed against them; and font
upload validated by magic bytes with only a URL + hash persisted (never base64, §13.3/§13.6),
including the duplicate-family conflict; clip-art upload, where the SVG is sanitised to
geometry and the document itself is discarded (§13.6, Rule 1); and **templates** (§5.7, T11), which
are promoted from a saved ``Design`` id rather than from a posted canvas and are re-validated before
the row exists.

An admin session is established by inserting a ``role=admin`` user directly and logging in over
HTTP, exactly as ``test_admin_products`` does.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.config import settings
from app.core.panels import (
    CrossAlign,
    LinePolicy,
    PanelRole,
    TextAlign,
    TextOrientation,
)
from app.core.security import hash_password
from app.models.configurator import DesignFont, PrintMethod, StoleBase, StoleStyle, VinylFinish
from app.models.design import Design
from app.models.setting import Setting
from app.models.template import DesignTemplate
from app.models.user import User, UserRole
from app.services.render.fonts import ResolvedFont, resolve_design_font
from app.services.stole_layout import freeze_style, layout_from_frozen, layout_of_style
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


def _bundled_font_bytes(family: str = "tajawal") -> bytes:
    """A real shipped binary, for the tests that need a font the render tier can actually load."""
    return (Path(settings.render_fonts_dir) / f"{family}.woff2").read_bytes()


def _resolve(font: DesignFont, cache_dir: Path) -> ResolvedFont:
    """Sync resolve, kept out of the async test bodies (ASYNC240 — it reads files)."""
    return resolve_design_font(font, cache_dir=cache_dir)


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


# --- Stole colours and styles (phase-7 T13) ---------------------------------
# The two *dimensions* of a stole. Before T13 neither had a write route, so the §15 claim held only
# for a colour someone had already put in the seed — a genuinely new cut, or a new fabric, needed a
# deploy.


def _colour_payload(**overrides: object) -> dict:
    payload = {
        "name_ar": "كحلي",
        "name_en": "Navy",
        "hex": "#0B1F3B",
        "fabric_type": "polyester",
        "allowed_methods": [PrintMethod.vinyl.value],
    }
    payload.update(overrides)
    return payload


def _panel_payload(role: PanelRole = PanelRole.left, **overrides: object) -> dict:
    """A side strip: text along its length, one line, aligned to the start."""
    payload = {
        "role": role.value,
        "print_area_width_mm": 250,
        "print_area_height_mm": 1600,
        "orientation": TextOrientation.along_length.value,
        "line_policy": LinePolicy.single_line_autofit.value,
        "default_align": TextAlign.start.value,
    }
    payload.update(overrides)
    return payload


def _style_payload(**overrides: object) -> dict:
    payload = {
        "code": "TWO_SIDE",
        "name_ar": "جانبان",
        "name_en": "Two Side",
        "panel_gap_mm": 40,
        "cross_align": CrossAlign.top.value,
        "panels": [_panel_payload(PanelRole.left), _panel_payload(PanelRole.right)],
    }
    payload.update(overrides)
    return payload


async def test_new_colour_and_cut_reach_the_storefront_through_the_api_alone(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """The §15 claim, performed end to end: a fabric, a cut, and the pair that sells them.

    Nothing here touches the seed or the code — three POSTs and the storefront offers a stole it
    has never seen, with the panel geometry the admin declared (Rule 4).
    """
    headers = await _login_admin(db_session, auth_client)

    colour_resp = await auth_client.post(
        "/admin/configurator/stole-colours", json=_colour_payload(), headers=headers
    )
    assert colour_resp.status_code == 201, colour_resp.text
    assert colour_resp.json()["allowed_methods"] == ["vinyl"]
    colour_id = colour_resp.json()["id"]

    style_resp = await auth_client.post(
        "/admin/configurator/stole-styles", json=_style_payload(), headers=headers
    )
    assert style_resp.status_code == 201, style_resp.text
    style = style_resp.json()
    style_id = style["id"]
    # `position` is never client-supplied — it is the order the panels arrived in.
    assert [(p["position"], p["role"]) for p in style["panels"]] == [(0, "LEFT"), (1, "RIGHT")]

    pair = await auth_client.post(
        "/admin/configurator/stoles",
        json=_stole_payload(stole_colour_id=colour_id, stole_style_id=style_id),
        headers=headers,
    )
    assert pair.status_code == 201, pair.text

    public = await auth_client.get("/configurator/stoles?locale=en")
    assert public.status_code == 200, public.text
    listed = public.json()
    assert "Navy" in [c["name"] for c in listed["colours"]]
    offered = next(s for s in listed["styles"] if s["id"] == style_id)
    assert offered["name"] == "Two Side" and offered["panel_gap_mm"] == 40
    assert [p["print_area_width_mm"] for p in offered["panels"]] == [250, 250]
    assert (colour_id, style_id) in {(p["colour_id"], p["style_id"]) for p in listed["stoles"]}


async def test_colour_update_and_deactivate_removes_the_pair_from_public(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """A colour is fully editable — nothing about it moves ink a customer already placed."""
    headers = await _login_admin(db_session, auth_client)
    style_id = await _seed_style(db_session)
    colour_id = (
        await auth_client.post(
            "/admin/configurator/stole-colours", json=_colour_payload(), headers=headers
        )
    ).json()["id"]
    await auth_client.post(
        "/admin/configurator/stoles",
        json=_stole_payload(stole_colour_id=colour_id, stole_style_id=style_id),
        headers=headers,
    )

    patched = await auth_client.patch(
        f"/admin/configurator/stole-colours/{colour_id}",
        json={"allowed_methods": ["sublimation", "vinyl"], "name_en": "Deep Navy"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["allowed_methods"] == ["sublimation", "vinyl"]
    assert patched.json()["hex"] == "#0B1F3B"  # untouched field preserved

    deleted = await auth_client.delete(
        f"/admin/configurator/stole-colours/{colour_id}", headers=headers
    )
    assert deleted.status_code == 200 and deleted.json()["is_active"] is False
    # Retiring either dimension removes the pair, without touching the pair's own row.
    public = await auth_client.get("/configurator/stoles?locale=en")
    assert public.json()["stoles"] == []
    admin_list = await auth_client.get("/admin/configurator/stole-colours", headers=headers)
    assert colour_id in [c["id"] for c in admin_list.json()]


async def test_style_rejects_two_panels_with_the_same_role(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """`role` carries a design across a style change; two LEFTs makes that carry-over ambiguous."""
    headers = await _login_admin(db_session, auth_client)
    resp = await auth_client.post(
        "/admin/configurator/stole-styles",
        json=_style_payload(panels=[_panel_payload(PanelRole.left)] * 2),
        headers=headers,
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == {"code": "admin.duplicate_panel_role"}


async def test_style_rejects_a_panel_larger_than_the_press_bed(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """The platen ceiling is a `Setting`, and 0 means the shop has not measured its press (D24)."""
    headers = await _login_admin(db_session, auth_client)
    oversized = _style_payload(
        panels=[_panel_payload(PanelRole.band, print_area_width_mm=900)],
    )

    # Unset → the check is off, and the same geometry is accepted.
    off = await auth_client.post(
        "/admin/configurator/stole-styles", json=oversized, headers=headers
    )
    assert off.status_code == 201, off.text

    db_session.add(Setting(key="configurator.max_panel_width_mm", value="500"))
    await db_session.commit()

    resp = await auth_client.post(
        "/admin/configurator/stole-styles",
        json=oversized | {"code": "TOO_WIDE"},
        headers=headers,
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == {"code": "admin.panel_exceeds_platen"}


async def test_style_geometry_is_replaced_wholesale_while_unreferenced(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """A PUT converges on exactly what was sent — the old panel rows go, they do not accumulate."""
    headers = await _login_admin(db_session, auth_client)
    style_id = (
        await auth_client.post(
            "/admin/configurator/stole-styles", json=_style_payload(), headers=headers
        )
    ).json()["id"]

    resp = await auth_client.put(
        f"/admin/configurator/stole-styles/{style_id}/panels",
        json={
            "panel_gap_mm": 60,
            "cross_align": CrossAlign.center.value,
            "panels": [_panel_payload(PanelRole.band, print_area_height_mm=1200)],
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["panel_gap_mm"] == 60 and body["cross_align"] == "CENTER"
    assert [(p["position"], p["role"]) for p in body["panels"]] == [(0, "BAND")]
    assert body["panels"][0]["print_area_height_mm"] == 1200

    # And the replacement is what the layer that turns rows into print areas now reads.
    style = await db_session.get(StoleStyle, style_id)
    await db_session.refresh(style)
    assert [p.role for p in layout_of_style(style)] == [PanelRole.band]


async def test_style_geometry_freezes_once_a_design_references_it(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """Q14 / D24: a saved design's coordinates are absolute, so its panels must stop moving.

    Labels stay editable throughout — renaming a cut changes no ink.
    """
    headers = await _login_admin(db_session, auth_client)
    design = await _seed_design(db_session)
    stole = await db_session.get(StoleBase, design.stole_base_id)
    style_id = stole.stole_style_id

    refused = await auth_client.put(
        f"/admin/configurator/stole-styles/{style_id}/panels",
        json={"panels": [_panel_payload(PanelRole.band)]},
        headers=headers,
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == {"code": "admin.style_in_use"}

    renamed = await auth_client.patch(
        f"/admin/configurator/stole-styles/{style_id}",
        json={"name_en": "Standard (2026)"},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name_en"] == "Standard (2026)"
    assert len(renamed.json()["panels"]) == 2  # geometry untouched by the rename


async def test_retiring_a_style_leaves_a_frozen_order_rendering_identically(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """The T13 acceptance clause: an order already paid for keeps its own layout, whatever the
    shop does to the live style afterwards (Rule 3, ``stole_layout.freeze_style``)."""
    headers = await _login_admin(db_session, auth_client)
    style = uniform_style("RETIRING", panel_count=2)
    db_session.add(style)
    await db_session.flush()
    frozen = freeze_style(style)  # what checkout writes into OrderItem.design_json
    before = layout_from_frozen(frozen)

    # The shop re-cuts and then retires the style. Nothing references it, so both are allowed.
    replaced = await auth_client.put(
        f"/admin/configurator/stole-styles/{style.id}/panels",
        json={
            "panel_gap_mm": 0,
            "panels": [_panel_payload(PanelRole.band, print_area_width_mm=100)],
        },
        headers=headers,
    )
    assert replaced.status_code == 200, replaced.text
    retired = await auth_client.delete(
        f"/admin/configurator/stole-styles/{style.id}", headers=headers
    )
    assert retired.status_code == 200 and retired.json()["is_active"] is False

    # The placed order's geometry is byte-for-byte what it was: same panels, same coordinates.
    assert layout_from_frozen(frozen) == before
    assert [(p.role, p.left_mm, p.width_mm) for p in before] == [
        (PanelRole.left, 0.0, 250.0),
        (PanelRole.right, 290.0, 250.0),
    ]


async def test_style_code_must_be_unique(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)
    first = await auth_client.post(
        "/admin/configurator/stole-styles", json=_style_payload(), headers=headers
    )
    assert first.status_code == 201, first.text

    clash = await auth_client.post(
        "/admin/configurator/stole-styles", json=_style_payload(name_en="Other"), headers=headers
    )
    assert clash.status_code == 409
    assert clash.json()["detail"] == {"code": "admin.style_code_taken"}


async def test_style_product_edge_must_name_a_real_product(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """The optional `PriceTier` edge (Phase-6 Q2) — a specific code, never an IntegrityError."""
    headers = await _login_admin(db_session, auth_client)
    resp = await auth_client.post(
        "/admin/configurator/stole-styles",
        json=_style_payload(product_id=999_999),
        headers=headers,
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == {"code": "admin.product_not_found"}


async def test_style_get_unknown_id(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    headers = await _login_admin(db_session, auth_client)
    resp = await auth_client.get("/admin/configurator/stole-styles/999999", headers=headers)
    assert resp.status_code == 404
    assert resp.json()["detail"] == {"code": "admin.stole_style_not_found"}


async def test_stole_pair_names_real_dimensions_and_is_offered_once(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """Two prices for the same cut in the same colour is an ambiguity, not a catalogue.

    Both halves used to reach the DB constraint and 500; §13.1 wants a code the admin can act on.
    """
    headers = await _login_admin(db_session, auth_client)
    style_id = await _seed_style(db_session)
    colour_id = await _seed_colour(db_session)

    unknown = await auth_client.post(
        "/admin/configurator/stoles",
        json=_stole_payload(stole_colour_id=999_999, stole_style_id=style_id),
        headers=headers,
    )
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == {"code": "admin.stole_colour_not_found"}

    payload = _stole_payload(stole_colour_id=colour_id, stole_style_id=style_id)
    assert (
        await auth_client.post("/admin/configurator/stoles", json=payload, headers=headers)
    ).status_code == 201
    duplicate = await auth_client.post("/admin/configurator/stoles", json=payload, headers=headers)
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == {"code": "admin.stole_pair_taken"}


async def test_style_write_routes_require_admin(auth_client: AsyncClient) -> None:
    for method, path in (
        ("post", "/admin/configurator/stole-styles"),
        ("post", "/admin/configurator/stole-colours"),
        ("put", "/admin/configurator/stole-styles/1/panels"),
    ):
        resp = await getattr(auth_client, method)(path, json={})
        assert resp.status_code == 401, path
        assert resp.json()["detail"] == {"code": "auth.not_authenticated"}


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


async def test_uploaded_font_resolves_for_the_render_tier_at_the_recorded_hash(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The §5.8-6 check, end to end (phase-7 T12).

    A font the shop uploads is resolvable by the render/measure tier, and the sha256 recorded at
    upload is the sha256 of the bytes that tier loads. Before T12 this could not hold at all: the
    upload wrote ``fonts/<uuid>.woff2`` through the ``StorageBackend`` and the resolver read
    ``<render_fonts_dir>/<family>.woff2``, so a shop font resolved for no server tier and every
    quote using it failed with ``design.font_unavailable``.

    The family is deliberately one the shipped bundle does not carry, so resolution can only
    succeed by going to storage.
    """
    storage_root = tmp_path / "storage"
    cache_dir = tmp_path / "font-cache"
    monkeypatch.setattr(settings, "storage_local_root", str(storage_root))
    headers = await _login_admin(db_session, auth_client)
    uploaded = _bundled_font_bytes()

    resp = await auth_client.post(
        "/admin/configurator/fonts",
        files={"file": ("nibras-kufi.woff2", uploaded, "font/woff2")},
        data={"family_name": "Nibras Kufi", "supports_arabic": "true"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()

    row = await db_session.scalar(select(DesignFont).where(DesignFont.family_name == "Nibras Kufi"))
    assert row is not None
    # The key is recorded beside the URL — the URL is what a browser fetches, the key is what the
    # render tier reads back through (a URL cannot be reversed into an object once storage is S3).
    assert row.storage_key is not None and row.storage_key.startswith("fonts/")
    assert "storage_key" not in body, "the storage key is never exposed in an API response"

    resolved = _resolve(row, cache_dir)

    # §5.8-6: the hash recorded at upload IS the hash of the bytes the render tier loaded, and the
    # bytes are the ones that were uploaded — not a substitute face.
    assert resolved.sha256 == body["file_sha256"]
    assert resolved.data == uploaded
    assert resolved.supports_arabic is True
    # Cached content-addressed, so the next resolve costs no storage read.
    assert (cache_dir / f"{body['file_sha256']}.font").read_bytes() == uploaded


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


async def test_font_licensing_fee_is_uploaded_edited_and_read_back(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§4's `font_licensing_surcharge` is a rate on the row, not a constant (Rule 4).

    The rate hangs on the family it describes, exactly as `VinylColor.price_per_press` hangs on the
    colour, so licensing a new face — or renegotiating what an existing one costs — is a row edit
    and never a deploy. Editable after upload for the same reason the binary is not: a licence
    changes without the face changing.
    """
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    headers = await _login_admin(db_session, auth_client)

    resp = await auth_client.post(
        "/admin/configurator/fonts",
        files={"file": ("licensed.woff2", _WOFF2_BYTES, "font/woff2")},
        data={"family_name": "Licensed Naskh", "licensing_fee": "8000"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    font_id = resp.json()["id"]
    assert resp.json()["licensing_fee"] == 8_000

    patched = await auth_client.patch(
        f"/admin/configurator/fonts/{font_id}",
        json={"licensing_fee": 12_000},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["licensing_fee"] == 12_000

    row = await db_session.get(DesignFont, font_id)
    assert row is not None and row.licensing_fee == 12_000


async def test_a_font_uploaded_without_a_licence_costs_nothing(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§4 calls the term *"optional, usually zero"*, so omitting it is the ordinary upload."""
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    headers = await _login_admin(db_session, auth_client)

    resp = await auth_client.post(
        "/admin/configurator/fonts",
        files={"file": ("free.woff2", _WOFF2_BYTES, "font/woff2")},
        data={"family_name": "Unlicensed Kufi"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["licensing_fee"] == 0


async def test_a_negative_licence_fee_is_refused(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A font that pays the customer is not a thing (§2 — money is unsigned minor units here)."""
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    headers = await _login_admin(db_session, auth_client)

    resp = await auth_client.post(
        "/admin/configurator/fonts",
        files={"file": ("neg.woff2", _WOFF2_BYTES, "font/woff2")},
        data={"family_name": "Negative", "licensing_fee": "-1"},
        headers=headers,
    )
    assert resp.status_code == 422
    assert not _files_under(tmp_path), "a rejected create must not touch storage"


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


# --- Templates (§5.7, §11) --------------------------------------------------

# The seeded Cairo binary's sha256 (assets/fonts/cairo.woff2) — the validator resolves and
# hash-verifies the real font to measure the design it is asked to promote.
_CAIRO_SHA256 = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"


def _template_canvas(*, left: float = 20.0, extra: list[dict] | None = None) -> dict:
    """A small in-bounds text object, the shape the editor serialises (mm, §5.4)."""
    return {
        "objects": [
            {
                "type": "textbox",
                "text": "Grad",
                "fontFamily": "Cairo",
                "fontSize": 40,
                "fill": "#ffffff",
                "left": left,
                "top": 20,
            },
            *(extra or []),
        ]
    }


async def _seed_design(
    db: AsyncSession,
    *,
    canvas: dict | None = None,
    method: PrintMethod = PrintMethod.sublimation,
) -> Design:
    """A saved design on an active stole, plus everything the validator needs to measure it."""
    style = uniform_style("TPL_STD", panel_count=2)
    db.add(style)
    fabric = colour("Ivory", hex_="#FFFFF0")
    db.add(fabric)
    await db.flush()

    stole = StoleBase(
        stole_colour_id=fabric.id,
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=10,
        is_active=True,
    )
    db.add(stole)
    db.add(
        DesignFont(
            family_name="Cairo",
            supports_arabic=True,
            file_path="fonts/cairo.woff2",
            file_sha256=_CAIRO_SHA256,
        )
    )
    db.add(Setting(key="configurator.max_vinyl_colors", value="4"))
    await db.flush()

    design = Design(
        session_id="tpl-session",
        stole_base_id=stole.id,
        method=method,
        canvas_json=canvas if canvas is not None else _template_canvas(),
        thumbnail_url="https://example.test/media/designs/source.png",
        share_token="tpl-share-token",
    )
    db.add(design)
    await db.flush()
    return design


def _template_payload(design_id: object, **overrides: object) -> dict:
    payload = {
        "design_id": str(design_id),
        "name_ar": "تصميم كلاسيكي",
        "name_en": "Classic",
        "category": "graduation",
        "sort_order": 0,
    }
    payload.update(overrides)
    return payload


async def test_template_created_from_design_copies_it_and_is_offered(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """The §11 loop for templates: promote a saved design, and a customer is offered it.

    The admin sends an **id**, never a canvas — everything that defines the template is read off
    the source row (Rule 3).
    """
    headers = await _login_admin(db_session, auth_client)
    design = await _seed_design(db_session)

    resp = await auth_client.post(
        "/admin/configurator/templates", json=_template_payload(design.id), headers=headers
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["stole_base_id"] == design.stole_base_id
    assert body["method"] == design.method.value
    assert body["canvas_json"] == design.canvas_json
    assert body["thumbnail_url"] == design.thumbnail_url
    assert body["is_active"] is True

    public = await auth_client.get("/configurator/templates?locale=ar")
    assert public.status_code == 200, public.text
    listed = public.json()
    assert [item["name"] for item in listed["items"]] == ["تصميم كلاسيكي"]
    assert listed["categories"] == ["graduation"]
    # The card carries no design data — the canvas arrives only via POST /designs/from-template.
    assert "canvas_json" not in listed["items"][0]


async def test_template_metadata_update_and_deactivate_removes_from_public(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)
    design = await _seed_design(db_session)
    created = await auth_client.post(
        "/admin/configurator/templates", json=_template_payload(design.id), headers=headers
    )
    template_id = created.json()["id"]

    renamed = await auth_client.patch(
        f"/admin/configurator/templates/{template_id}",
        json={"name_en": "Classic Graduation", "sort_order": 5},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name_en"] == "Classic Graduation"
    assert renamed.json()["sort_order"] == 5
    # Metadata only: the promoted canvas is untouched by a PATCH.
    assert renamed.json()["canvas_json"] == design.canvas_json

    removed = await auth_client.delete(
        f"/admin/configurator/templates/{template_id}", headers=headers
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["is_active"] is False

    public = await auth_client.get("/configurator/templates?locale=en")
    assert public.json()["items"] == []
    # Soft-deleted, never hard-deleted: the admin can still see (and re-activate) the row.
    assert await db_session.get(DesignTemplate, template_id) is not None


async def test_template_rejects_out_of_bounds_source_with_its_own_code(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """A design that would not validate cannot become a template — and the admin is told why.

    The 422 carries the underlying ``design.*`` code rather than a generic "invalid", so the fix
    (move the text back onto the platen) is obvious (§13.1).
    """
    headers = await _login_admin(db_session, auth_client)
    # Far past the 250 mm platen and the 40 mm inter-panel gap — ink no press can lay down.
    design = await _seed_design(db_session, canvas=_template_canvas(left=5_000.0))

    resp = await auth_client.post(
        "/admin/configurator/templates", json=_template_payload(design.id), headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "design.object_out_of_bounds"
    assert await db_session.scalar(select(DesignTemplate.id)) is None


async def test_template_rejects_source_carrying_a_customer_image(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """An uploaded asset belongs to the session that uploaded it, so a template cannot carry one.

    Refused at authoring time with its own code, rather than shipping a row that fails for every
    customer who clicks it.
    """
    headers = await _login_admin(db_session, auth_client)
    image = {
        "type": "image",
        "assetId": "00000000-0000-4000-8000-000000000001",
        "left": 10,
        "top": 10,
        "width": 100,
        "height": 100,
    }
    design = await _seed_design(db_session, canvas=_template_canvas(extra=[image]))

    resp = await auth_client.post(
        "/admin/configurator/templates", json=_template_payload(design.id), headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "admin.template_image_not_supported"


async def test_template_rejects_unknown_source_design(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    headers = await _login_admin(db_session, auth_client)
    resp = await auth_client.post(
        "/admin/configurator/templates",
        json=_template_payload("00000000-0000-4000-8000-0000000000ff"),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "admin.template_source_design_not_found"
