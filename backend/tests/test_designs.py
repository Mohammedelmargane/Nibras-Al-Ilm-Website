"""Design save / resume / share API + add-configured-item-to-cart (SPEC §3, §5.3, §13, §15).

Exercises the T6 surface against the throwaway ``nibras_test`` database (rolled back per test):
create → resume by id (owner-scoped) and by ``share_token`` (cross-session); autosave via ``PUT``;
the Rule-3 gate rejecting an invalid design at **create** and again at **cart-add** (a design that
bypassed create); a valid design becoming a cart line whose ``unit_price`` came from the
PricingService (Rule 2); the §13.4 save rate limit (429); thumbnail storage as a **URL, never
base64** (§13.3), with a bad-magic thumbnail rejected by content (§13.6); and **starting from a
template** (§5.7, T11) — a server-side copy into a new row the session owns, re-validated exactly
like any other save, leaving the template itself untouched.

A guest session is established over HTTP so the cookie + CSRF token round-trip like a browser's;
``get_redis_client`` and ``get_session_store`` share one ``fakeredis``.
"""

from __future__ import annotations

import base64
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core import storage
from app.core.config import settings
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.configurator import DesignFont, PrintMethod, StoleBase, VinylColor, VinylFinish
from app.models.design import Design
from app.models.setting import Setting
from app.models.template import DesignTemplate
from app.services import design as design_service
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, uniform_style

# The seeded Cairo binary's sha256 (assets/fonts/cairo.woff2) — the validator resolves and
# hash-verifies the real font to measure text exactly (§13.1, §5.8-6).
CAIRO_SHA256 = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name

# The smallest valid PNG (1×1 transparent), base64-encoded — a real magic-byte-passing thumbnail.
_PNG_1PX = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


@dataclass
class DesignSeed:
    normal_stole_id: int  # allowed_methods = ["sublimation", "vinyl"], base 120_000
    dark_stole_id: int  # allowed_methods = ["vinyl"] only


async def _seed(db: AsyncSession) -> DesignSeed:
    style = uniform_style()
    db.add(style)
    await db.flush()

    def stole(name: str, methods: list[str]) -> StoleBase:
        fabric = colour(name, allowed_methods=methods)
        db.add(fabric)
        return StoleBase(
            colour=fabric,
            stole_style_id=style.id,
            base_price=120_000,
            stock_qty=10,
            is_active=True,
        )

    normal = stole("normal", ["sublimation", "vinyl"])
    dark = stole("dark", ["vinyl"])
    db.add_all([normal, dark])
    db.add(
        VinylColor(
            name_ar="أبيض",
            name_en="White",
            hex="#FFFFFF",
            finish=VinylFinish.standard,
            price_per_press=5_000,
            stock_length_mm=20_000,
        )
    )
    # file_sha256 is the font's two-tier identity (§5.8-6): the validator now resolves and
    # verifies the real binary, so a row without a hash is not a realistic row.
    db.add(
        DesignFont(
            family_name="Cairo",
            supports_arabic=True,
            file_path="fonts/cairo.woff2",
            file_sha256=CAIRO_SHA256,
        )
    )
    db.add_all(
        [
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
            Setting(key="tax.rate_percent", value="0"),
            Setting(key="configurator.max_vinyl_colors", value="4"),
            Setting(key="pricing.method_surcharge.sublimation", value="3000"),
            Setting(key="pricing.setup_fee", value="0"),
        ]
    )
    await db.flush()
    return DesignSeed(normal_stole_id=normal.id, dark_stole_id=dark.id)


@pytest.fixture
async def seed(db_session: AsyncSession) -> DesignSeed:
    return await _seed(db_session)


def _make_client(db_session: AsyncSession) -> AsyncClient:
    """A fresh ASGI client sharing the test DB session + one fakeredis (distinct guest session)."""
    fake_redis = fake_aioredis.FakeRedis(decode_responses=True)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _override_store() -> AsyncIterator[SessionStore]:
        yield SessionStore(fake_redis)

    async def _override_redis() -> AsyncIterator[object]:
        yield fake_redis

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_session_store] = _override_store
    app.dependency_overrides[get_redis_client] = _override_redis
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def design_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async with _make_client(db_session) as ac:
        try:
            yield ac
        finally:
            app.dependency_overrides.clear()


async def _guest(client: AsyncClient) -> dict[str, str]:
    resp = await client.post("/auth/guest")
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


def _canvas() -> dict:
    """A small in-bounds text object (mm) that passes the validator.

    ``fontFamily`` and ``fill`` are both required: the validator now shapes the design to measure
    it, and a text object that names no font cannot be shaped, while one with no hex fill cannot be
    colour-separated for a cut file. The editor always sets both.
    """
    return {
        "objects": [
            {
                "type": "textbox",
                "text": "Grad",
                "fontFamily": "Cairo",
                "fontSize": 40,
                "fill": "#ffffff",
                "left": 20,
                "top": 20,
            }
        ]
    }


# --- Create + resume --------------------------------------------------------------------------


async def test_create_then_get_returns_same_canvas(design_client, seed):
    headers = await _guest(design_client)
    canvas = _canvas()
    create = await design_client.post(
        "/designs",
        json={
            "stole_base_id": seed.normal_stole_id,
            "method": "sublimation",
            "canvas_json": canvas,
        },
        headers=headers,
    )
    assert create.status_code == 201, create.text
    body = create.json()
    assert body["canvas_json"] == canvas
    assert body["method"] == "sublimation"
    assert body["share_token"]  # a resume/share credential was generated
    assert body["thumbnail_url"] is None

    got = await design_client.get(f"/designs/{body['id']}")
    assert got.status_code == 200, got.text
    assert got.json()["canvas_json"] == canvas


async def test_other_session_cannot_resume_by_id(design_client, db_session, seed):
    headers = await _guest(design_client)
    create = await design_client.post(
        "/designs",
        json={"stole_base_id": seed.normal_stole_id, "method": "sublimation", "canvas_json": {}},
        headers=headers,
    )
    design_id = create.json()["id"]

    async with _make_client(db_session) as other:
        await _guest(other)  # a different guest session
        resp = await other.get(f"/designs/{design_id}")
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "design.not_found"


async def test_resume_by_share_token_crosses_sessions(design_client, db_session, seed):
    headers = await _guest(design_client)
    canvas = _canvas()
    create = await design_client.post(
        "/designs",
        json={
            "stole_base_id": seed.normal_stole_id,
            "method": "sublimation",
            "canvas_json": canvas,
        },
        headers=headers,
    )
    token = create.json()["share_token"]

    async with _make_client(db_session) as other:
        await _guest(other)
        resp = await other.get(f"/designs/shared/{token}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["canvas_json"] == canvas


async def test_put_autosaves_canvas(design_client, seed):
    headers = await _guest(design_client)
    create = await design_client.post(
        "/designs",
        json={"stole_base_id": seed.normal_stole_id, "method": "sublimation", "canvas_json": {}},
        headers=headers,
    )
    design_id = create.json()["id"]

    updated = _canvas()
    put = await design_client.put(
        f"/designs/{design_id}", json={"canvas_json": updated}, headers=headers
    )
    assert put.status_code == 200, put.text
    assert put.json()["canvas_json"] == updated
    # Persisted — a fresh GET reflects the autosaved state.
    got = await design_client.get(f"/designs/{design_id}")
    assert got.json()["canvas_json"] == updated


# --- Rule 3: server-side re-validation (§13.1) ------------------------------------------------


async def test_create_rejects_method_not_allowed(design_client, seed):
    """A dark stole (vinyl-only) with sublimation is rejected at save with a specific code."""
    headers = await _guest(design_client)
    resp = await design_client.post(
        "/designs",
        json={"stole_base_id": seed.dark_stole_id, "method": "sublimation", "canvas_json": {}},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "design.method_not_allowed"


async def test_add_invalid_design_to_cart_is_rejected(design_client, db_session, seed):
    """Rule 3 at the **cart boundary**: a design that bypassed create validation (inserted with a
    disallowed method) is still rejected at add-time, not only at save."""
    headers = await _guest(design_client)
    session_id = design_client.cookies.get(settings.session_cookie_name)

    design = Design(
        session_id=session_id,
        stole_base_id=seed.dark_stole_id,  # allows vinyl only
        method=PrintMethod.sublimation,  # disallowed — would never pass create
        canvas_json={},
        share_token="test-token-cart-reject",
    )
    db_session.add(design)
    await db_session.flush()

    resp = await design_client.post(
        "/cart/items",
        json={"design_id": str(design.id), "quantity": 1},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "design.method_not_allowed"


async def test_add_valid_design_to_cart_prices_via_service(design_client, seed):
    """A valid design becomes a cart line whose unit_price is the server formula, not the client."""
    headers = await _guest(design_client)
    create = await design_client.post(
        "/designs",
        json={
            "stole_base_id": seed.normal_stole_id,
            "method": "sublimation",
            "canvas_json": _canvas(),
        },
        headers=headers,
    )
    design_id = create.json()["id"]

    resp = await design_client.post(
        "/cart/items", json={"design_id": design_id, "quantity": 2}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert len(body["items"]) == 1
    line = body["items"][0]
    assert line["item_type"] == "design"
    assert line["design_id"] == design_id
    assert line["method"] == "sublimation"
    # base 120_000 + sublimation surcharge 3_000 (both from DB rows) — server-computed.
    assert line["unit_price"] == 123_000
    assert line["line_total"] == 246_000
    assert body["subtotal"] == 246_000


async def test_add_unowned_design_to_cart_404(design_client, db_session, seed):
    headers = await _guest(design_client)
    other = Design(
        session_id="someone-else",
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json={},
        share_token="test-token-unowned",
    )
    db_session.add(other)
    await db_session.flush()

    resp = await design_client.post(
        "/cart/items", json={"design_id": str(other.id), "quantity": 1}, headers=headers
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "cart.design_unavailable"


# --- Rate limit (§13.4) + thumbnails (§13.3 / §13.6) -----------------------------------------


async def test_save_spam_trips_rate_limiter(design_client, seed, monkeypatch):
    monkeypatch.setattr(settings, "design_save_rate_limit_max", 2)
    headers = await _guest(design_client)
    payload = {"stole_base_id": seed.normal_stole_id, "method": "sublimation", "canvas_json": {}}
    assert (await design_client.post("/designs", json=payload, headers=headers)).status_code == 201
    assert (await design_client.post("/designs", json=payload, headers=headers)).status_code == 201
    resp = await design_client.post("/designs", json=payload, headers=headers)
    assert resp.status_code == 429, resp.text
    assert resp.json()["detail"]["code"] == "design.rate_limited"


async def test_thumbnail_stored_as_url_not_base64(design_client, seed, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    headers = await _guest(design_client)
    resp = await design_client.post(
        "/designs",
        json={
            "stole_base_id": seed.normal_stole_id,
            "method": "sublimation",
            "canvas_json": {},
            "thumbnail_data_url": f"data:image/png;base64,{_PNG_1PX}",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    url = resp.json()["thumbnail_url"]
    assert url and url.startswith("http")
    assert "base64" not in url and not url.startswith("data:")


async def test_thumbnail_bad_magic_rejected(design_client, seed):
    headers = await _guest(design_client)
    not_an_image = base64.b64encode(b"this is not an image").decode()
    resp = await design_client.post(
        "/designs",
        json={
            "stole_base_id": seed.normal_stole_id,
            "method": "sublimation",
            "canvas_json": {},
            "thumbnail_data_url": f"data:image/png;base64,{not_an_image}",
        },
        headers=headers,
    )
    assert resp.status_code == 415, resp.text
    assert resp.json()["detail"]["code"] == "design.thumbnail_unsupported_type"


# --- Starting from a template (§5.7) ----------------------------------------------------------


async def _seed_template(
    db: AsyncSession,
    seed: DesignSeed,
    *,
    canvas: dict | None = None,
    method: PrintMethod = PrintMethod.sublimation,
    is_active: bool = True,
    stole_base_id: int | None = None,
) -> DesignTemplate:
    template = DesignTemplate(
        name_ar="تصميم كلاسيكي",
        name_en="Classic",
        stole_base_id=stole_base_id if stole_base_id is not None else seed.normal_stole_id,
        method=method,
        canvas_json=canvas if canvas is not None else _canvas(),
        thumbnail_url="https://example.test/media/templates/classic.png",
        category="graduation",
        sort_order=0,
        is_active=is_active,
    )
    db.add(template)
    await db.flush()
    return template


async def test_from_template_creates_a_new_design_and_leaves_the_template_alone(
    design_client, db_session, seed
):
    """The §5.7 loop: load a template, edit it, save — the shop's row is never touched.

    The customer's design is a **copy**, not a reference, which is what lets the shop edit or retire
    a template without reaching into work someone has already saved.
    """
    headers = await _guest(design_client)
    template = await _seed_template(db_session, seed)
    original = dict(template.canvas_json)

    resp = await design_client.post(
        "/designs/from-template", json={"template_id": template.id}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["stole_base_id"] == seed.normal_stole_id
    assert body["method"] == "sublimation"
    assert body["canvas_json"] == original
    assert body["thumbnail_url"] == template.thumbnail_url
    assert body["share_token"]  # a real design row, with its own resume/share credential

    # It is this session's design: resumable by id, like any other.
    got = await design_client.get(f"/designs/{body['id']}")
    assert got.status_code == 200, got.text

    # Editing the copy does not write through to the template.
    edited = {"objects": [{**original["objects"][0], "text": "Mine"}]}
    put = await design_client.put(
        f"/designs/{body['id']}", json={"canvas_json": edited}, headers=headers
    )
    assert put.status_code == 200, put.text
    await db_session.refresh(template)
    assert template.canvas_json == original


async def test_a_method_switched_after_loading_a_template_reaches_the_cart(
    design_client, db_session, seed
):
    """Found on the sixth manual pass (T40): a template's method stuck to the order.

    Loading a template writes the design row immediately, with the template's method, and every
    later save was a canvas-only ``PUT`` — so switching to vinyl in the editor never reached the
    row, and the cart and checkout read sublimation off it.
    """
    headers = await _guest(design_client)
    template = await _seed_template(db_session, seed, method=PrintMethod.sublimation)
    loaded = await design_client.post(
        "/designs/from-template", json={"template_id": template.id}, headers=headers
    )
    assert loaded.status_code == 201, loaded.text
    design_id = loaded.json()["id"]

    put = await design_client.put(
        f"/designs/{design_id}",
        json={"stole_base_id": seed.normal_stole_id, "method": "vinyl", "canvas_json": _canvas()},
        headers=headers,
    )
    assert put.status_code == 200, put.text
    assert put.json()["method"] == "vinyl"
    assert (await design_client.get(f"/designs/{design_id}")).json()["method"] == "vinyl"

    cart = await design_client.post(
        "/cart/items", json={"design_id": design_id, "quantity": 1}, headers=headers
    )
    assert cart.status_code == 201, cart.text
    assert cart.json()["items"][0]["method"] == "vinyl"


async def test_an_autosave_carries_a_stole_change(design_client, seed):
    """The stole goes stale the same way: a colour picked after the row exists must reach it."""
    headers = await _guest(design_client)
    create = await design_client.post(
        "/designs",
        json={"stole_base_id": seed.normal_stole_id, "method": "vinyl", "canvas_json": {}},
        headers=headers,
    )
    design_id = create.json()["id"]

    put = await design_client.put(
        f"/designs/{design_id}",
        json={"stole_base_id": seed.dark_stole_id, "method": "vinyl", "canvas_json": _canvas()},
        headers=headers,
    )
    assert put.status_code == 200, put.text
    assert put.json()["stole_base_id"] == seed.dark_stole_id


async def test_an_autosave_to_a_stole_that_does_not_exist_is_refused(design_client, seed):
    """The column is a foreign key, so a missing stole is a specific 422 rather than a 500."""
    headers = await _guest(design_client)
    create = await design_client.post(
        "/designs",
        json={"stole_base_id": seed.normal_stole_id, "method": "sublimation", "canvas_json": {}},
        headers=headers,
    )
    design_id = create.json()["id"]

    put = await design_client.put(
        f"/designs/{design_id}",
        json={"stole_base_id": 9_999_999, "method": "sublimation", "canvas_json": {}},
        headers=headers,
    )
    assert put.status_code == 422, put.text
    assert put.json()["detail"]["code"] == "design.stole_not_found"


async def test_from_template_rejects_an_out_of_bounds_template_on_save(
    design_client, db_session, seed
):
    """Loading a template does not bypass validation (§13.1).

    The template is inserted directly, the way one that went stale after its platen changed would
    look. The copy is rejected with the same specific code the customer's own design would get —
    never silently corrected onto the platen.
    """
    headers = await _guest(design_client)
    off_platen = {"objects": [{**_canvas()["objects"][0], "left": 5_000}]}
    template = await _seed_template(db_session, seed, canvas=off_platen)

    resp = await design_client.post(
        "/designs/from-template", json={"template_id": template.id}, headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "design.object_out_of_bounds"


async def test_from_template_rejects_a_template_whose_method_the_stole_forbids(
    design_client, db_session, seed
):
    """A template that has gone stale fails on the same rule a hand-made design would."""
    headers = await _guest(design_client)
    template = await _seed_template(
        db_session, seed, method=PrintMethod.sublimation, stole_base_id=seed.dark_stole_id
    )

    resp = await design_client.post(
        "/designs/from-template", json={"template_id": template.id}, headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "design.method_not_allowed"


async def test_from_template_404s_for_a_retired_template(design_client, db_session, seed):
    """A retired template answers exactly as an unknown one does — it is simply not offered."""
    headers = await _guest(design_client)
    template = await _seed_template(db_session, seed, is_active=False)

    retired = await design_client.post(
        "/designs/from-template", json={"template_id": template.id}, headers=headers
    )
    assert retired.status_code == 404, retired.text
    assert retired.json()["detail"]["code"] == "design.template_not_found"

    unknown = await design_client.post(
        "/designs/from-template", json={"template_id": template.id + 1_000}, headers=headers
    )
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == retired.json()["detail"]


async def test_another_session_cannot_resume_a_template_derived_design(
    design_client, db_session, seed
):
    """The copy is owned by the session that made it — ordinary design scoping, no exception."""
    headers = await _guest(design_client)
    template = await _seed_template(db_session, seed)
    created = await design_client.post(
        "/designs/from-template", json={"template_id": template.id}, headers=headers
    )
    design_id = created.json()["id"]

    async with _make_client(db_session) as other:
        await _guest(other)
        resp = await other.get(f"/designs/{design_id}")
    assert resp.status_code == 404, resp.text


# --- §13.5: the image address a resumed design comes back with (phase-7 T10) --------------------


def _image_canvas(asset_id: uuid.UUID, src: str) -> dict:
    """A serialized canvas holding one placed image and one textbox beside it."""
    return {
        "version": "6.0.0",
        "objects": [
            {"type": "Textbox", "text": "خريج", "left": 10, "top": 10},
            {"type": "Image", "assetId": str(asset_id), "src": src, "left": 20, "top": 20},
        ],
    }


async def _stored_asset(db_session: AsyncSession, session_id: str = "sess-t10") -> UploadedAsset:
    asset_id = uuid.uuid4()
    asset = UploadedAsset(
        id=asset_id,
        user_id=None,
        session_id=session_id,
        original_filename="photo.png",
        stored_url=f"http://localhost:8000/media/assets/{asset_id.hex}.png",
        storage_key=f"assets/{asset_id.hex}.png",
        mime="image/png",
        size_bytes=1024,
        preflight_result={"kind": "image_dpi", "width_px": 1200, "height_px": 800},
        virus_scan_status=VirusScanStatus.pending,
    )
    db_session.add(asset)
    await db_session.flush()
    return asset


async def test_a_resumed_design_carries_a_freshly_signed_image_source(db_session: AsyncSession):
    """The address Fabric serialized months ago is a 403 once `assets/` is signed, so the read
    layer replaces it with one minted now — from the row's storage key, not from the stale URL."""
    asset = await _stored_asset(db_session)
    stale = f"http://localhost:8000/media/assets/{asset.id.hex}.png?exp=1&sig=long-gone"

    refreshed = await design_service.with_live_image_sources(
        db_session, _image_canvas(asset.id, stale)
    )

    src = refreshed["objects"][1]["src"]
    assert src != stale
    params = parse_qs(urlsplit(src).query)
    assert urlsplit(src).path == f"/media/{asset.storage_key}"
    assert (
        storage.check_signature(
            asset.storage_key, expires=params["exp"][0], signature=params["sig"][0]
        )
        is None
    )
    # Only the image is touched; the rest of the canvas is the customer's design, untouched.
    assert refreshed["objects"][0] == {"type": "Textbox", "text": "خريج", "left": 10, "top": 10}
    assert refreshed["version"] == "6.0.0"


async def test_refreshing_sources_does_not_rewrite_the_stored_canvas(db_session: AsyncSession):
    """A copy is returned. The persisted `src` stays exactly as inert as it always was — which is
    why signing a prefix needed no migration, and why a credential is never written to a column."""
    asset = await _stored_asset(db_session)
    stored = _image_canvas(asset.id, asset.stored_url)

    await design_service.with_live_image_sources(db_session, stored)

    assert stored["objects"][1]["src"] == asset.stored_url


async def test_an_image_whose_asset_is_gone_keeps_the_address_it_has(db_session: AsyncSession):
    """An unresolvable reference is the design validator's finding at the next quote (Rule 3), not
    a read route's — so nothing is blanked here."""
    missing = uuid.uuid4()
    canvas = _image_canvas(missing, "http://localhost:8000/media/assets/gone.png")

    refreshed = await design_service.with_live_image_sources(db_session, canvas)

    assert refreshed["objects"][1]["src"] == "http://localhost:8000/media/assets/gone.png"


async def test_a_canvas_with_no_images_is_returned_untouched(db_session: AsyncSession):
    """The common case pays nothing: no image objects, no query, the same object back."""
    canvas = {"version": "6.0.0", "objects": [{"type": "Textbox", "text": "خريج"}]}
    assert await design_service.with_live_image_sources(db_session, canvas) is canvas
