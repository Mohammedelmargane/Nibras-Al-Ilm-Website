"""The §9 upload order, end to end (SPEC §3, §4, §9, §13.1/§13.3/§13.6).

Phase-7 T5. Everything about the *file* was built in T2–T4; this is the **line**: upload → cart →
checkout → a frozen record an order dispute can read. Exercised over the ASGI transport against the
throwaway ``nibras_test`` database, so the route, the Rule-3 gate and the freeze are all covered by
the path a browser actually takes.

What each group is here to prove:

* **Pricing** — an upload line prices through the one ``PricingService`` from ``PriceTier`` rows
  and crosses its quantity break, and lifting the Phase-2 gate admitted ``upload`` and *only*
  ``upload``: a ``configurable`` product is still refused (Rule 2/4, D3).
* **The Rule-3 gate** — every refusal it can make, each with its own code, at cart-add **and**
  again at checkout: no artwork, foreign artwork, artwork on the wrong product, a §5.7 image passed
  off as a print file, an infected file, and warnings that were never acknowledged (§13.1).
* **D14** — a file still ``pending`` its virus scan checks out; only ``infected`` refuses.
* **The freeze** — the order carries the URL, the preflight record, the findings at the size
  actually ordered and the acknowledgement, and goes on saying the same thing after the asset row
  is changed underneath it (Rule 3, D10).

The artwork fixtures are the same builders ``test_preflight`` uses, so the DPI numbers asserted
here are the ones that module already proves the checks compute.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from io import BytesIO

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core.config import settings
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.cart import CartItem
from app.models.catalogue import Category, PriceTier, Product, ProductType, ProductVariant
from app.models.commerce import ShippingRate, ShippingRateType, ShippingZone
from app.models.order import Order, OrderItem
from app.models.setting import Setting
from app.services import preflight, virusscan
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name

# A4 in millimetres — the size the seeded A4 variant orders, and what every DPI number below is
# stated against.
A4_MM = (210.0, 297.0)


# --- Fixtures ----------------------------------------------------------------------------------


def _png(size: tuple[int, int]) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size).save(buffer, format="PNG")
    return buffer.getvalue()


def _tiff(size: tuple[int, int]) -> bytes:
    buffer = BytesIO()
    Image.new("CMYK", size).save(buffer, format="TIFF")
    return buffer.getvalue()


# 96 DPI at A4 — warns on resolution (and, being RGB, on colour mode too).
SOFT_PNG = _png((794, 1123))
# 300 DPI at A4 and CMYK: nothing about it warns except the checks TIFF cannot answer.
SHARP_TIFF = _tiff((2480, 3508))


@dataclass
class UploadSeed:
    a4_variant_id: int  # PRINT-UPLOAD-A4-alike: 210 x 297, delta 0, tiers 95/80 at 20+
    a3_variant_id: int  # 297 x 420, delta +25_000
    stole_variant_id: int  # an ordinary standard product — takes no artwork
    conf_variant_id: int  # a configurable product — still not purchasable as a variant line
    flat_rate_id: int


async def _seed(db: AsyncSession) -> UploadSeed:
    category = Category(slug="cat", name_ar="فئة", name_en="Cat", sort_order=0)
    db.add(category)
    await db.flush()

    upload = Product(
        category_id=category.id,
        slug="print-your-design",
        name_ar="اطبع تصميمك",
        name_en="Print Your Design",
        type=ProductType.upload,
        base_price=95_000,
        is_active=True,
    )
    stole = Product(
        category_id=category.id,
        slug="stole",
        name_ar="وشاح",
        name_en="Stole",
        type=ProductType.standard,
        base_price=75_000,
        is_active=True,
    )
    configurable = Product(
        category_id=category.id,
        slug="configurable",
        name_ar="قابل للتصميم",
        name_en="Configurable",
        type=ProductType.configurable,
        base_price=120_000,
        is_active=True,
    )
    db.add_all([upload, stole, configurable])
    await db.flush()

    # The seeded ladder (scripts/seed.py): 95_000 to 19, 80_000 from 20 — the break this file
    # crosses to prove an upload line prices from rows, not from code.
    for min_qty, max_qty, unit_price in [(1, 19, 95_000), (20, None, 80_000)]:
        db.add(
            PriceTier(product_id=upload.id, min_qty=min_qty, max_qty=max_qty, unit_price=unit_price)
        )

    # `width_mm`/`height_mm` on the variant's attributes — where the ordered size lives (D12).
    a4 = ProductVariant(
        product_id=upload.id,
        sku="PRINT-UPLOAD-A4",
        attributes={"size_en": "A4", "width_mm": 210, "height_mm": 297},
        price_delta=0,
        stock_qty=999,
    )
    a3 = ProductVariant(
        product_id=upload.id,
        sku="PRINT-UPLOAD-A3",
        attributes={"size_en": "A3", "width_mm": 297, "height_mm": 420},
        price_delta=25_000,
        stock_qty=999,
    )
    navy = ProductVariant(product_id=stole.id, sku="STOLE-NAVY", price_delta=0, stock_qty=40)
    conf = ProductVariant(product_id=configurable.id, sku="CONF", price_delta=0, stock_qty=5)
    db.add_all([a4, a3, navy, conf])

    zone = ShippingZone(
        code="tripoli",
        name_ar="طرابلس",
        name_en="Tripoli",
        regions=["Tripoli"],
        is_default=True,
        cod_surcharge=0,
        cod_max_total=None,
        is_active=True,
    )
    db.add(zone)
    await db.flush()
    flat = ShippingRate(
        shipping_zone_id=zone.id,
        name_ar="توصيل",
        name_en="Delivery",
        rate_type=ShippingRateType.flat,
        price=15_000,
        sort_order=0,
        is_active=True,
    )
    db.add(flat)
    db.add_all(
        [
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
            Setting(key="tax.rate_percent", value="0"),
            Setting(key="payment.bank_transfer.bank_name", value="Bank X"),
            Setting(key="payment.bank_transfer.account_name", value="Nibras"),
            Setting(key="payment.bank_transfer.account_number", value="123456"),
            Setting(key="payment.bank_transfer.iban", value="LY00123456"),
        ]
    )
    await db.flush()

    return UploadSeed(
        a4_variant_id=a4.id,
        a3_variant_id=a3.id,
        stole_variant_id=navy.id,
        conf_variant_id=conf.id,
        flat_rate_id=flat.id,
    )


@pytest.fixture
async def seed(db_session: AsyncSession) -> UploadSeed:
    return await _seed(db_session)


def _make_client(db_session: AsyncSession) -> AsyncClient:
    """A fresh ASGI client on the test session + its own fakeredis (so its own guest session)."""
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
async def client(
    db_session: AsyncSession, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    # Uploaded artwork lands in a temp dir, never the working tree.
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    async with _make_client(db_session) as ac:
        try:
            yield ac
        finally:
            app.dependency_overrides.clear()


async def _guest(client: AsyncClient) -> dict[str, str]:
    resp = await client.post("/auth/guest")
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


async def _upload(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    data: bytes = SHARP_TIFF,
    filename: str = "artwork.tif",
    content_type: str = "image/tiff",
    variant_id: int | None = None,
):
    return await client.post(
        "/uploads/artwork",
        files={"file": (filename, data, content_type)},
        params={} if variant_id is None else {"variant_id": variant_id},
        headers=headers,
    )


async def _upload_id(client: AsyncClient, headers: dict[str, str], **kwargs) -> str:
    resp = await _upload(client, headers, **kwargs)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _upload_soft(client: AsyncClient, headers: dict[str, str], variant_id: int):
    """Upload the 96-DPI A4 fixture — the one that warns, and so the one acknowledgement needs."""
    return await _upload(
        client,
        headers,
        data=SOFT_PNG,
        filename="poster.png",
        content_type="image/png",
        variant_id=variant_id,
    )


def _warnings(body: dict) -> list[str]:
    return [f["code"] for f in body["findings"] if f["severity"] == preflight.SEVERITY_WARN]


async def _add(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    variant_id: int,
    asset_id: str | None = None,
    quantity: int = 1,
    acknowledged: list[str] | None = None,
):
    payload: dict = {"variant_id": variant_id, "quantity": quantity}
    if asset_id is not None:
        payload["uploaded_asset_id"] = asset_id
    if acknowledged is not None:
        payload["acknowledged_warnings"] = acknowledged
    return await client.post("/cart/items", json=payload, headers=headers)


def _checkout_body(*, rate_id: int, grand_total: int) -> dict:
    return {
        "customer_name": "سيف",
        "customer_phone": "0910000000",
        "language": "ar",
        "shipping_address": {
            "recipient_name": "سيف",
            "phone": "0910000000",
            "line1": "شارع 1",
            "city": "Tripoli",
            "region": "Tripoli",
        },
        "shipping_rate_id": rate_id,
        "payment_method": "bank_transfer",
        "expected_grand_total": grand_total,
    }


async def _order(db: AsyncSession) -> Order:
    return await db.scalar(select(Order).options(selectinload(Order.items)))


# --- The route --------------------------------------------------------------------------------


async def test_uploading_artwork_returns_its_preflight_report(client, seed):
    headers = await _guest(client)
    resp = await _upload_soft(client, headers, seed.a4_variant_id)

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["format"] == "png"
    assert body["checked_at_size"] == {"width_mm": 210.0, "height_mm": 297.0}
    # One finding per check, never a silence for what could not be inspected (D11).
    assert len(body["findings"]) == len(preflight.ALL_CHECKS)
    assert preflight.CHECK_DPI in _warnings(body)
    # Never scanned yet, and that is reported rather than acted on here (D14).
    assert body["virus_scan_status"] == "pending"
    assert body["acknowledged_warnings"] is None


async def test_the_response_carries_no_bytes_and_no_storage_handle(client, seed):
    """§13.3 / §13.5: a URL is never base64, and an internal key is nobody's business."""
    headers = await _guest(client)
    resp = await _upload_soft(client, headers, seed.a4_variant_id)
    body = resp.text
    assert "base64" not in body
    assert "storage_key" not in body
    assert "stored_url" not in body


async def test_the_type_comes_from_the_bytes_not_the_name(client, seed):
    """§13.6: a text file called ``.pdf`` is a text file."""
    headers = await _guest(client)
    resp = await _upload(
        client,
        headers,
        data=b"this is not a pdf",
        filename="invoice.pdf",
        content_type="application/pdf",
    )
    assert resp.status_code == 415
    assert resp.json()["detail"]["code"] == "artwork.unsupported_type"


async def test_a_file_over_the_cap_is_refused(client, seed, db_session):
    db_session.add(Setting(key="upload.max_bytes", value="1024", description="test"))
    await db_session.flush()
    headers = await _guest(client)
    resp = await _upload_soft(client, headers, seed.a4_variant_id)
    assert resp.status_code == 413
    assert resp.json()["detail"]["code"] == "artwork.too_large"


async def test_a_corrupt_file_is_the_one_hard_block(client, seed):
    """§9: warnings never block; a file that will not open does, and never becomes a row."""
    headers = await _guest(client)
    truncated = SOFT_PNG[:40]
    resp = await _upload(
        client, headers, data=truncated, filename="poster.png", content_type="image/png"
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == preflight.PREFLIGHT_CORRUPT


async def test_the_scan_is_enqueued_after_the_upload(client, seed, rq_broker):
    headers = await _guest(client)
    await _upload_id(client, headers)
    assert rq_broker.keys("rq:job:*"), "no virus-scan job was enqueued (§9)"


async def test_re_asking_at_a_different_size_recomputes_the_findings(client, seed):
    """The `dpi-report` precedent: a verdict is a file *paired with a size*, not the file alone."""
    headers = await _guest(client)
    asset_id = await _upload_id(
        client, headers, data=SHARP_TIFF, filename="art.tif", variant_id=seed.a4_variant_id
    )

    at_a3 = await client.get(
        f"/uploads/artwork/{asset_id}", params={"variant_id": seed.a3_variant_id}
    )
    assert at_a3.status_code == 200, at_a3.text
    body = at_a3.json()
    assert body["checked_at_size"] == {"width_mm": 297.0, "height_mm": 420.0}
    # 300 DPI at A4 is only 212 at A3 — the same bytes, a bigger sheet, a warning.
    assert preflight.CHECK_DPI in _warnings(body)


async def test_another_session_cannot_read_the_artwork(client, seed, db_session):
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers)

    async with _make_client(db_session) as stranger:
        await _guest(stranger)
        resp = await stranger.get(f"/uploads/artwork/{asset_id}")
    assert resp.status_code == 404


# --- Pricing (Rule 2, D3) ---------------------------------------------------------------------


async def test_an_upload_line_prices_from_price_tier_rows(client, seed):
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    resp = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, quantity=5)

    assert resp.status_code == 201, resp.text
    line = resp.json()["items"][0]
    assert line["item_type"] == "upload"
    assert line["unit_price"] == 95_000
    assert line["line_total"] == 475_000


async def test_the_quantity_break_is_crossed_from_rows_not_code(client, seed):
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, quantity=19)
    body = (await client.get("/cart")).json()
    assert body["items"][0]["unit_price"] == 95_000

    item_id = body["items"][0]["id"]
    resp = await client.patch(f"/cart/items/{item_id}", json={"quantity": 20}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"][0]["unit_price"] == 80_000


async def test_the_variant_delta_still_applies(client, seed):
    headers = await _guest(client)
    # 300 DPI at A4 is 212 at A3, so this file warns at the bigger sheet — acknowledged, because
    # what is under test here is the money, not the gate.
    upload = await _upload(client, headers, variant_id=seed.a3_variant_id)
    resp = await _add(
        client,
        headers,
        variant_id=seed.a3_variant_id,
        asset_id=upload.json()["id"],
        acknowledged=_warnings(upload.json()),
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["items"][0]["unit_price"] == 120_000  # 95_000 + 25_000


async def test_lifting_the_gate_admitted_upload_and_nothing_else(client, seed):
    """`configurable` is bought as a design line and is still refused as a variant one."""
    headers = await _guest(client)
    resp = await _add(client, headers, variant_id=seed.conf_variant_id)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "cart.item_not_purchasable"


# --- The Rule-3 gate at cart-add (§13.1) ------------------------------------------------------


async def test_an_upload_line_without_artwork_is_refused(client, seed):
    headers = await _guest(client)
    resp = await _add(client, headers, variant_id=seed.a4_variant_id)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "cart.artwork_required"


async def test_artwork_on_an_ordinary_product_is_refused(client, seed):
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers)
    resp = await _add(client, headers, variant_id=seed.stole_variant_id, asset_id=asset_id)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "cart.artwork_not_allowed"


async def test_another_sessions_artwork_404s_like_a_foreign_design(client, seed, db_session):
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers)

    async with _make_client(db_session) as stranger:
        stranger_headers = await _guest(stranger)
        resp = await _add(
            stranger, stranger_headers, variant_id=seed.a4_variant_id, asset_id=asset_id
        )
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "cart.artwork_unavailable"


async def test_a_missing_asset_answers_the_same_404(client, seed):
    headers = await _guest(client)
    resp = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=str(uuid.uuid4()))
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "cart.artwork_unavailable"


async def test_a_configurator_image_cannot_be_passed_off_as_print_artwork(client, seed):
    """The mirror of `assets.report_for` refusing an artwork record — the safe direction."""
    headers = await _guest(client)
    upload = await client.post(
        "/assets",
        files={"file": ("photo.png", SOFT_PNG, "image/png")},
        headers=headers,
    )
    assert upload.status_code == 201, upload.text
    resp = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=upload.json()["id"])
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "cart.artwork_unreadable"


async def test_a_warning_must_be_acknowledged_before_the_line_is_accepted(client, seed):
    headers = await _guest(client)
    resp = await _upload_soft(client, headers, seed.a4_variant_id)
    asset_id = resp.json()["id"]
    warned = _warnings(resp.json())
    assert warned, "the 96-DPI fixture is supposed to warn"

    refused = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id)
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "cart.artwork_warnings_unacknowledged"

    accepted = await _add(
        client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, acknowledged=warned
    )
    assert accepted.status_code == 201, accepted.text


async def test_acknowledging_a_different_warning_does_not_count(client, seed):
    """§13.1: a tick against the wrong code is not a tick against this one."""
    headers = await _guest(client)
    resp = await _upload_soft(client, headers, seed.a4_variant_id)
    refused = await _add(
        client,
        headers,
        variant_id=seed.a4_variant_id,
        asset_id=resp.json()["id"],
        acknowledged=["preflight.bleed"],
    )
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "cart.artwork_warnings_unacknowledged"


async def test_the_acknowledgement_is_recorded_on_the_asset(client, seed, db_session):
    """D10: recorded so a customer who leaves and comes back does not lose it."""
    headers = await _guest(client)
    resp = await _upload_soft(client, headers, seed.a4_variant_id)
    asset_id = resp.json()["id"]
    warned = _warnings(resp.json())
    await _add(
        client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, acknowledged=warned
    )

    asset = await db_session.get(UploadedAsset, uuid.UUID(asset_id))
    await db_session.refresh(asset)
    assert sorted(asset.acknowledged_warnings) == sorted(warned)
    assert asset.acknowledged_at is not None
    # And the cart shows it back, so a returning customer sees what they already accepted.
    line = (await client.get("/cart")).json()["items"][0]
    assert sorted(line["artwork_acknowledged"]) == sorted(warned)
    assert line["artwork_filename"] == "poster.png"


async def test_what_is_recorded_is_the_servers_warning_set_not_the_clients_list(
    client, seed, db_session
):
    """Rule 3: the client's list is a record that they clicked, never the record of what is true."""
    headers = await _guest(client)
    resp = await _upload_soft(client, headers, seed.a4_variant_id)
    asset_id = resp.json()["id"]
    warned = _warnings(resp.json())
    await _add(
        client,
        headers,
        variant_id=seed.a4_variant_id,
        asset_id=asset_id,
        acknowledged=[*warned, "preflight.invented_by_the_client"],
    )

    asset = await db_session.get(UploadedAsset, uuid.UUID(asset_id))
    await db_session.refresh(asset)
    assert "preflight.invented_by_the_client" not in asset.acknowledged_warnings


async def test_an_infected_file_is_refused_at_cart_add(client, seed, db_session):
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    asset = await db_session.get(UploadedAsset, uuid.UUID(asset_id))
    asset.virus_scan_status = VirusScanStatus.infected
    await db_session.flush()

    resp = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == virusscan.VIRUS_SCAN_INFECTED


async def test_two_different_files_at_one_size_are_two_lines(client, seed):
    """They share a size and nothing else — merging them would print one job twice."""
    headers = await _guest(client)
    first = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    second = await _upload_id(
        client,
        headers,
        data=_tiff((2481, 3509)),
        filename="other.tif",
        variant_id=seed.a4_variant_id,
    )
    await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=first)
    resp = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=second)

    assert resp.status_code == 201, resp.text
    assert len(resp.json()["items"]) == 2


async def test_the_same_file_at_one_size_merges(client, seed):
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, quantity=2)
    resp = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, quantity=3)

    assert len(resp.json()["items"]) == 1
    assert resp.json()["items"][0]["quantity"] == 5


async def test_a_run_larger_than_nominal_stock_is_not_refused(client, seed, db_session):
    """A print service is made to order: its variant names a size, not a shelf (T5, 2026-09-05).

    The seeded `PRINT-UPLOAD-*` rows carry a nominal `stock_qty`, nothing decrements it, and the
    tier ladder is open-ended above 20 — so measuring a run against it would refuse a big order
    with "insufficient stock", a limit the shop never set.
    """
    headers = await _guest(client)
    variant = await db_session.get(ProductVariant, seed.a4_variant_id)
    variant.stock_qty = 10
    await db_session.flush()

    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    resp = await _add(
        client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, quantity=500
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["items"][0]["quantity"] == 500


async def test_an_ordinary_product_is_still_held_to_its_stock(client, seed, db_session):
    """The exemption is for upload lines only — a countable item is still counted."""
    headers = await _guest(client)
    variant = await db_session.get(ProductVariant, seed.stole_variant_id)
    variant.stock_qty = 10
    await db_session.flush()

    resp = await _add(client, headers, variant_id=seed.stole_variant_id, quantity=500)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "cart.insufficient_stock"


async def test_a_pending_scan_does_not_block_the_cart(client, seed):
    """D14: §9 gates staff access, not the customer — a slow scanner is not a lost sale."""
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    resp = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id)
    assert resp.status_code == 201, resp.text


# --- Checkout: the gate again, and the freeze -------------------------------------------------


async def _checkout_one(client, seed, *, quantity: int = 1, asset_id: str | None = None) -> dict:
    headers = await _guest(client)
    if asset_id is None:
        asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    add = await _add(
        client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, quantity=quantity
    )
    assert add.status_code == 201, add.text
    total = add.json()["grand_total"] + 15_000
    resp = await client.post(
        "/checkout",
        json=_checkout_body(rate_id=seed.flat_rate_id, grand_total=total),
        headers=headers,
    )
    return {"response": resp, "headers": headers, "asset_id": asset_id}


async def test_an_upload_order_checks_out_and_freezes_its_artwork(client, seed, db_session):
    result = await _checkout_one(client, seed, quantity=3)
    assert result["response"].status_code == 201, result["response"].text
    assert result["response"].json()["subtotal"] == 285_000  # 3 × 95_000, from the tier rows

    order = await _order(db_session)
    item = order.items[0]
    assert str(item.uploaded_asset_id) == result["asset_id"]

    snapshot = item.artwork_snapshot
    assert snapshot["asset_id"] == result["asset_id"]
    assert snapshot["original_filename"] == "artwork.tif"
    # The URL the shop fetches the file by — the bytes never travel (§13.3).
    assert snapshot["stored_url"]
    assert "base64" not in snapshot["stored_url"]
    # The §9 record as it stood, plus the findings at the size actually ordered.
    assert snapshot["preflight"]["kind"] == preflight.PREFLIGHT_KIND
    assert snapshot["ordered_size"] == {"width_mm": 210.0, "height_mm": 297.0}
    assert len(snapshot["findings"]) == len(preflight.ALL_CHECKS)
    assert "acknowledgement" in snapshot


async def test_the_frozen_record_survives_the_asset_changing_afterwards(client, seed, db_session):
    """Rule 3: an order dispute asks what was accepted, not what the file says today."""
    result = await _checkout_one(client, seed)
    assert result["response"].status_code == 201, result["response"].text
    order = await _order(db_session)
    before = dict(order.items[0].artwork_snapshot)

    asset = await db_session.get(UploadedAsset, uuid.UUID(result["asset_id"]))
    asset.original_filename = "renamed-after-the-order.tif"
    asset.preflight_result = {"kind": "artwork", "findings": []}
    asset.acknowledged_warnings = []
    await db_session.flush()
    db_session.expire(order.items[0])

    order = await _order(db_session)
    assert order.items[0].artwork_snapshot == before


async def test_the_acknowledgement_is_frozen_with_the_line(client, seed, db_session):
    headers = await _guest(client)
    resp = await _upload_soft(client, headers, seed.a4_variant_id)
    asset_id = resp.json()["id"]
    warned = _warnings(resp.json())
    add = await _add(
        client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, acknowledged=warned
    )
    assert add.status_code == 201, add.text
    total = add.json()["grand_total"] + 15_000
    checkout = await client.post(
        "/checkout",
        json=_checkout_body(rate_id=seed.flat_rate_id, grand_total=total),
        headers=headers,
    )
    assert checkout.status_code == 201, checkout.text

    order = await _order(db_session)
    acknowledgement = order.items[0].artwork_snapshot["acknowledgement"]
    assert sorted(acknowledgement["codes"]) == sorted(warned)
    assert acknowledgement["at"] is not None


async def test_a_tampered_total_is_still_refused_on_an_upload_line(client, seed):
    """Rule 2 holds on the new path exactly as on the old one."""
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id, quantity=2)
    resp = await client.post(
        "/checkout",
        json=_checkout_body(rate_id=seed.flat_rate_id, grand_total=1_000),
        headers=headers,
    )
    assert resp.status_code == 409
    assert resp.json()["detail"]["grand_total"] == 205_000  # 2 × 95_000 + 15_000 shipping


async def test_a_file_found_infected_after_the_cart_stops_the_checkout(client, seed, db_session):
    """The gate runs again at checkout, not only when the line was added (§13.1)."""
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    add = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id)
    total = add.json()["grand_total"] + 15_000

    asset = await db_session.get(UploadedAsset, uuid.UUID(asset_id))
    asset.virus_scan_status = VirusScanStatus.infected
    await db_session.flush()

    resp = await client.post(
        "/checkout",
        json=_checkout_body(rate_id=seed.flat_rate_id, grand_total=total),
        headers=headers,
    )
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == virusscan.VIRUS_SCAN_INFECTED
    assert await db_session.scalar(select(Order)) is None


async def test_a_warning_raised_after_the_cart_stops_the_checkout(client, seed, db_session):
    """A shop recalibrating `upload.warn_dpi` re-opens the question the customer answered."""
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    add = await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id)
    assert add.status_code == 201, add.text
    total = add.json()["grand_total"] + 15_000

    # 300 DPI was fine; ask for 1200 and the same file now warns.
    db_session.add(Setting(key=preflight.WARN_DPI_SETTING, value="1200", description="test"))
    await db_session.flush()

    resp = await client.post(
        "/checkout",
        json=_checkout_body(rate_id=seed.flat_rate_id, grand_total=total),
        headers=headers,
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "checkout.artwork_warnings_unacknowledged"
    assert await db_session.scalar(select(Order)) is None


async def test_the_customer_can_read_their_artwork_back_on_the_order(client, seed):
    headers = await _guest(client)
    resp = await _upload_soft(client, headers, seed.a4_variant_id)
    warned = _warnings(resp.json())
    add = await _add(
        client,
        headers,
        variant_id=seed.a4_variant_id,
        asset_id=resp.json()["id"],
        acknowledged=warned,
    )
    checkout = await client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.flat_rate_id, grand_total=add.json()["grand_total"] + 15_000
        ),
        headers=headers,
    )
    assert checkout.status_code == 201, checkout.text

    lookup = await client.post(
        "/orders/lookup",
        json={"order_number": checkout.json()["order_number"], "phone": "0910000000"},
        headers=headers,
    )
    assert lookup.status_code == 200, lookup.text
    artwork = lookup.json()["items"][0]["artwork"]
    assert artwork["filename"] == "poster.png"
    assert sorted(artwork["acknowledged"]) == sorted(warned)
    assert artwork["ordered_size"] == {"width_mm": 210.0, "height_mm": 297.0}
    # §13.5: the customer is never handed a link into the non-public artwork prefix.
    assert "stored_url" not in artwork


# --- The §9 staff gate sees the new reference -------------------------------------------------


async def test_the_virus_gate_sees_an_upload_orders_artwork(client, seed, db_session):
    """`order_asset_ids` gained the upload reference, so production still cannot run unscanned."""
    result = await _checkout_one(client, seed)
    assert result["response"].status_code == 201, result["response"].text
    order = await _order(db_session)

    assert virusscan.order_asset_ids(order) == {uuid.UUID(result["asset_id"])}
    with pytest.raises(virusscan.AssetNotScanned):
        await virusscan.assert_order_assets_clean(db_session, order)


# --- The cart line's own shape ----------------------------------------------------------------


async def test_the_cart_row_carries_the_artwork_reference(client, seed, db_session):
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id)

    row = await db_session.scalar(select(CartItem))
    assert str(row.uploaded_asset_id) == asset_id
    assert row.design_id is None


async def test_deleting_the_asset_takes_its_line_with_it(client, seed, db_session):
    """CASCADE: a line whose file is gone is unfulfillable, not a job with nothing to print."""
    headers = await _guest(client)
    asset_id = await _upload_id(client, headers, variant_id=seed.a4_variant_id)
    await _add(client, headers, variant_id=seed.a4_variant_id, asset_id=asset_id)

    await db_session.delete(await db_session.get(UploadedAsset, uuid.UUID(asset_id)))
    await db_session.flush()
    assert await db_session.scalar(select(CartItem)) is None


async def test_an_order_item_outlives_its_asset(client, seed, db_session):
    """The mirror decision: no FK on the order side — an order is a record, not a live reference."""
    result = await _checkout_one(client, seed)
    assert result["response"].status_code == 201, result["response"].text

    await db_session.delete(await db_session.get(UploadedAsset, uuid.UUID(result["asset_id"])))
    await db_session.flush()

    item = await db_session.scalar(select(OrderItem))
    assert str(item.uploaded_asset_id) == result["asset_id"]
    assert item.artwork_snapshot["original_filename"] == "artwork.tif"
