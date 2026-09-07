"""§13.5 guest-asset retention sweep (Phase-7 T11, Q13/D22).

The sweep **deletes customer uploads**, and nothing in the database would stop it doing that
wrongly: ``design.canvas_json`` names an asset inside JSONB with no foreign key,
``order_item.uploaded_asset_id`` deliberately carries none, and ``cart_item.uploaded_asset_id`` is
``ON DELETE CASCADE`` — so a mistake there would take the customer's cart line with it, silently.
Half of this file is therefore about what must **survive**, one test per way an asset can be held.

Everything is asserted against the storage backend as well as the row, the way ``test_virusscan``
does: the point of the task is that the *bytes* go, and a row deleted without its object would pass
a row-only assertion while leaving the file on disk for ever.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from app.core.storage import LocalStorageBackend
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.cart import Cart, CartItem
from app.models.catalogue import Category, Product, ProductType, ProductVariant
from app.models.configurator import PrintMethod, StoleBase
from app.models.design import Design
from app.models.order import Order, OrderItem, OrderStatus, PaymentMethod, PaymentStatus
from app.models.setting import Setting
from app.models.user import User, UserRole
from app.services import assets as asset_service
from app.services import virusscan
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, uniform_style

pytestmark = pytest.mark.db


# --- Fixtures ----------------------------------------------------------------------------------


@pytest.fixture
def storage(tmp_path) -> LocalStorageBackend:
    return LocalStorageBackend(str(tmp_path / "media"), "http://testserver/media")


_IMAGE_PX = (400, 200)


def _png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", _IMAGE_PX, (200, 40, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


def _days_ago(days: float) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


async def _seed_asset(
    db: AsyncSession,
    storage: LocalStorageBackend,
    *,
    age_days: float = 60.0,
    user_id: uuid.UUID | None = None,
    prefix: str = "assets",
    preview: bool = False,
) -> UploadedAsset:
    """One stored guest upload, aged by writing ``created_at`` rather than waiting a month."""
    data = _png()
    key = f"{prefix}/{uuid.uuid4().hex}.png"
    url = storage.save(key, data, content_type="image/png")
    preflight: dict = {"kind": "image_dpi", "width_px": _IMAGE_PX[0], "height_px": _IMAGE_PX[1]}
    if preview:
        # The §9 artwork shape: a preflight preview stored under `artwork/`, which exists only
        # because this asset does.
        preview_key = f"{asset_service_thumbnail_prefix()}/{uuid.uuid4().hex}.png"
        preflight = {
            "kind": "artwork",
            "thumbnail": {
                "status": "stored",
                "url": storage.save(preview_key, data, content_type="image/png"),
                "storage_key": preview_key,
            },
        }
    asset = UploadedAsset(
        user_id=user_id,
        session_id=None if user_id is not None else "a-lapsed-guest",
        original_filename="crest.png",
        stored_url=url,
        storage_key=key,
        mime="image/png",
        size_bytes=len(data),
        preflight_result=preflight,
        virus_scan_status=VirusScanStatus.pending,
        created_at=_days_ago(age_days),
    )
    db.add(asset)
    await db.flush()
    return asset


def asset_service_thumbnail_prefix() -> str:
    """The §9 preview prefix, read from the module that writes it rather than retyped."""
    from app.services.preflight import THUMBNAIL_PREFIX

    return THUMBNAIL_PREFIX


def _image_canvas(asset_id: uuid.UUID) -> dict:
    """A canvas placing one uploaded image, with a forged ``src`` neither tier dereferences."""
    return {
        "version": "6.9.1",
        "objects": [
            {
                "type": "Image",
                "assetId": str(asset_id),
                "src": "http://169.254.169.254/latest/meta-data/",
                "left": 40,
                "top": 100,
                "width": _IMAGE_PX[0],
                "height": _IMAGE_PX[1],
                "scaleX": 0.25,
                "scaleY": 0.25,
            }
        ],
    }


async def _seed_design(db: AsyncSession, asset_id: uuid.UUID) -> Design:
    style = uniform_style(code=f"UNI-{uuid.uuid4().hex[:6]}")
    db.add(style)
    await db.flush()
    fabric = colour(f"c-{uuid.uuid4().hex[:6]}", allowed_methods=["sublimation"])
    db.add(fabric)
    await db.flush()
    base = StoleBase(
        colour=fabric,
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=10,
        is_active=True,
    )
    db.add(base)
    await db.flush()
    design = Design(
        session_id="a-lapsed-guest",
        stole_base_id=base.id,
        method=PrintMethod.sublimation,
        canvas_json=_image_canvas(asset_id),
        share_token=uuid.uuid4().hex,
    )
    db.add(design)
    await db.flush()
    return design


async def _seed_cart_line(db: AsyncSession, asset_id: uuid.UUID) -> CartItem:
    category = Category(
        slug=f"cat-{uuid.uuid4().hex[:6]}", name_ar="فئة", name_en="Cat", sort_order=0
    )
    db.add(category)
    await db.flush()
    product = Product(
        category_id=category.id,
        slug=f"upload-{uuid.uuid4().hex[:6]}",
        name_ar="اطبع تصميمك",
        name_en="Print Your Design",
        type=ProductType.upload,
        base_price=95_000,
        is_active=True,
    )
    db.add(product)
    await db.flush()
    variant = ProductVariant(
        product_id=product.id,
        sku=f"PRINT-{uuid.uuid4().hex[:6]}",
        attributes={"size_en": "A4", "width_mm": 210, "height_mm": 297},
        price_delta=0,
        stock_qty=999,
    )
    db.add(variant)
    cart = Cart(session_id="a-lapsed-guest")
    db.add(cart)
    await db.flush()
    line = CartItem(
        cart_id=cart.id,
        product_variant_id=variant.id,
        uploaded_asset_id=asset_id,
        quantity=1,
    )
    db.add(line)
    await db.flush()
    return line


async def _seed_order_item(
    db: AsyncSession,
    *,
    artwork_asset_id: uuid.UUID | None = None,
    design_json: dict | None = None,
) -> OrderItem:
    order = Order(
        order_number=f"NB-2026-{uuid.uuid4().int % 9000 + 1000:04d}",
        customer_name="Ahmed Salem",
        customer_phone="0910000000",
        language="ar",
        status=OrderStatus.payment_confirmed,
        payment_status=PaymentStatus.paid,
        payment_method=PaymentMethod.cash_on_delivery,
        subtotal=120_000,
        discount=0,
        tax=0,
        shipping_total=0,
        grand_total=120_000,
    )
    db.add(order)
    await db.flush()
    item = OrderItem(
        order_id=order.id,
        uploaded_asset_id=artwork_asset_id,
        product_snapshot={"type": "upload"},
        design_json=design_json,
        price_breakdown={},
        quantity=1,
        unit_price=120_000,
        line_total=120_000,
    )
    db.add(item)
    await db.flush()
    return item


async def _sweep(db: AsyncSession, storage: LocalStorageBackend) -> asset_service.AssetSweepResult:
    return await asset_service.sweep_expired_guest_assets(db, storage=storage)


# --- The window (Rule 4, D22) -------------------------------------------------------------------


async def test_the_window_is_a_setting_row_and_defaults_to_the_shops_thirty_days(
    db_session: AsyncSession,
) -> None:
    assert await asset_service.guest_retention_days(db_session) == 30.0
    db_session.add(Setting(key=asset_service.GUEST_ASSET_RETENTION_DAYS_SETTING, value="14"))
    await db_session.flush()
    assert await asset_service.guest_retention_days(db_session) == 14.0


async def test_a_malformed_window_falls_back_rather_than_deleting_on_a_typo(
    db_session: AsyncSession,
) -> None:
    """ "No opinion" and "an unparseable opinion" both mean the default — but see the next test:
    an opinion someone actually typed as zero means *off*, which is the opposite direction."""
    db_session.add(Setting(key=asset_service.GUEST_ASSET_RETENTION_DAYS_SETTING, value="soon"))
    await db_session.flush()
    assert await asset_service.guest_retention_days(db_session) == 30.0


async def test_a_zero_window_switches_the_sweep_off_instead_of_deleting_everything(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The one place this module inverts its own convention (D22).

    ``_setting_float`` treats a non-positive value as malformed and reverts to the spec's number,
    because a disabled DPI check is a manufacturing risk. Here the operation deletes customer data,
    so a value someone deliberately typed as 0 must stop the sweep, not fall back to 30 days of
    deletions.
    """
    db_session.add(Setting(key=asset_service.GUEST_ASSET_RETENTION_DAYS_SETTING, value="0"))
    asset = await _seed_asset(db_session, storage, age_days=400)
    key = asset.storage_key
    await db_session.flush()

    result = await _sweep(db_session, storage)

    assert result == asset_service.AssetSweepResult(
        considered=0, deleted=0, retained=0, objects_deleted=0
    )
    assert await db_session.get(UploadedAsset, asset.id) is not None
    assert storage.exists(key)


# --- What is reclaimed --------------------------------------------------------------------------


async def test_an_unreferenced_guest_asset_past_the_window_loses_its_row_and_its_bytes(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    asset = await _seed_asset(db_session, storage, age_days=31)
    asset_id, key = asset.id, asset.storage_key

    result = await _sweep(db_session, storage)

    assert result.considered == 1
    assert result.deleted == 1
    assert result.objects_deleted == 1
    assert await db_session.get(UploadedAsset, asset_id) is None
    assert not storage.exists(key), "the bytes are the point of the task, not the row"


async def test_an_asset_inside_the_window_is_not_a_candidate_at_all(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    asset = await _seed_asset(db_session, storage, age_days=29)

    result = await _sweep(db_session, storage)

    assert result.considered == 0
    assert await db_session.get(UploadedAsset, asset.id) is not None
    assert storage.exists(asset.storage_key)


async def test_the_ninth_section_preview_goes_with_the_artwork_it_was_rendered_from(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """An `artwork/` preview exists only because its asset does; leaving it behind would orphan a
    reduced-resolution copy of the customer's print file with nothing left to name it."""
    asset = await _seed_asset(db_session, storage, age_days=31, preview=True)
    preview_key = asset.preflight_result["thumbnail"]["storage_key"]
    key = asset.storage_key

    result = await _sweep(db_session, storage)

    assert result.deleted == 1
    assert result.objects_deleted == 2
    assert not storage.exists(key)
    assert not storage.exists(preview_key)


async def test_a_quarantined_object_is_deleted_from_quarantine_not_from_the_public_prefix(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """T4 moves an infected object and rewrites ``storage_key``; reading the column rather than
    rebuilding an ``assets/`` path is what makes the malware bytes actually go."""
    asset = await _seed_asset(db_session, storage, age_days=31, prefix=virusscan.QUARANTINE_PREFIX)
    asset.virus_scan_status = VirusScanStatus.infected
    key = asset.storage_key
    await db_session.flush()
    assert key.startswith(f"{virusscan.QUARANTINE_PREFIX}/")

    result = await _sweep(db_session, storage)

    assert result.deleted == 1
    assert not storage.exists(key)


# --- What must survive --------------------------------------------------------------------------


async def test_an_asset_placed_on_a_saved_design_is_never_swept(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The reference lives in JSONB with no foreign key, so this is held by the reference walk
    alone — the test that would silently pass if the canvas reader ever drifted."""
    asset = await _seed_asset(db_session, storage, age_days=400)
    await _seed_design(db_session, asset.id)

    result = await _sweep(db_session, storage)

    assert result.considered == 1
    assert result.deleted == 0
    assert await db_session.get(UploadedAsset, asset.id) is not None
    assert storage.exists(asset.storage_key)


async def test_an_asset_on_a_live_cart_line_is_never_swept_and_the_line_survives(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """``cart_item.uploaded_asset_id`` is ON DELETE CASCADE: getting this wrong would not raise,
    it would quietly delete the customer's cart line along with their file."""
    asset = await _seed_asset(db_session, storage, age_days=400)
    line = await _seed_cart_line(db_session, asset.id)

    result = await _sweep(db_session, storage)

    assert result.deleted == 0
    assert await db_session.get(UploadedAsset, asset.id) is not None
    assert storage.exists(asset.storage_key)
    assert await db_session.get(CartItem, line.id) is not None


async def test_an_asset_held_only_by_a_frozen_order_line_is_never_swept(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The §9 artwork case. ``OrderItem`` carries **no** foreign key on purpose — an order
    outlives what it points at — so nothing but this walk stands between a placed order and a
    deleted file."""
    asset = await _seed_asset(db_session, storage, age_days=400)
    await _seed_order_item(db_session, artwork_asset_id=asset.id)

    result = await _sweep(db_session, storage)

    assert result.deleted == 0
    assert await db_session.get(UploadedAsset, asset.id) is not None
    assert storage.exists(asset.storage_key)


async def test_an_asset_placed_inside_a_frozen_design_snapshot_is_never_swept(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    asset = await _seed_asset(db_session, storage, age_days=400)
    await _seed_order_item(
        db_session,
        design_json={"canvas_json": _image_canvas(asset.id), "method": "sublimation"},
    )

    result = await _sweep(db_session, storage)

    assert result.deleted == 0
    assert await db_session.get(UploadedAsset, asset.id) is not None


async def test_an_asset_placed_only_on_a_seventh_section_unit_canvas_is_never_swept(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """A class order's per-graduate units each carry their own substituted canvas, and a photograph
    may appear on one of them and on no master. Reading only the master would delete it."""
    master = await _seed_asset(db_session, storage, age_days=400)
    unit = await _seed_asset(db_session, storage, age_days=400)
    await _seed_order_item(
        db_session,
        design_json={
            "canvas_json": _image_canvas(master.id),
            "personalization": {
                "fields": ["name"],
                "units": [{"unit_index": 1, "canvas_json": _image_canvas(unit.id)}],
            },
        },
    )

    result = await _sweep(db_session, storage)

    assert result.considered == 2
    assert result.deleted == 0
    assert await db_session.get(UploadedAsset, unit.id) is not None


async def test_a_registered_accounts_orphaned_upload_is_left_alone(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The stated scope boundary (D22): the sweep reclaims rows with **no owner able to reach
    them**. A registered account is a durable owner; a lapsed guest session is not."""
    user = User(
        email=f"{uuid.uuid4().hex}@example.com",
        password_hash="x",
        full_name="Ahmed Salem",
        role=UserRole.customer,
    )
    db_session.add(user)
    await db_session.flush()
    owned = await _seed_asset(db_session, storage, age_days=400, user_id=user.id)
    guest = await _seed_asset(db_session, storage, age_days=400)

    result = await _sweep(db_session, storage)

    assert result.considered == 1, "the registered row is not even a candidate"
    assert result.deleted == 1
    assert await db_session.get(UploadedAsset, owned.id) is not None
    assert storage.exists(owned.storage_key)
    assert await db_session.get(UploadedAsset, guest.id) is None


# --- Re-running, and failing --------------------------------------------------------------------


async def test_the_sweep_is_idempotent(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    await _seed_asset(db_session, storage, age_days=31)

    first = await _sweep(db_session, storage)
    second = await _sweep(db_session, storage)

    assert first.deleted == 1
    assert second == asset_service.AssetSweepResult(
        considered=0, deleted=0, retained=0, objects_deleted=0
    )


async def test_an_asset_whose_bytes_will_not_delete_keeps_its_row_for_the_next_pass(
    db_session: AsyncSession,
    storage: LocalStorageBackend,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deleting the row anyway would turn a storage failure into an object nothing can ever name
    again. The row is the only handle on those bytes, so it is kept and retried."""
    asset = await _seed_asset(db_session, storage, age_days=31)

    def _explode(key: str) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(storage, "delete", _explode)
    result = await _sweep(db_session, storage)

    assert result.retained == 1
    assert result.deleted == 0
    assert await db_session.get(UploadedAsset, asset.id) is not None

    monkeypatch.undo()
    again = await _sweep(db_session, storage)
    assert again.deleted == 1
    assert not storage.exists(asset.storage_key)


# --- The reference walk, directly ---------------------------------------------------------------


async def test_the_reference_walk_answers_only_about_the_candidates_it_was_given(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """It is a filter over a candidate set, not an inventory of every referenced asset — which is
    what keeps the returned set bounded by the sweep's own batch rather than by the design table."""
    referenced = await _seed_asset(db_session, storage, age_days=400)
    await _seed_design(db_session, referenced.id)

    assert await asset_service.referenced_asset_ids(db_session, set()) == set()
    assert await asset_service.referenced_asset_ids(db_session, {uuid.uuid4()}) == set()
    assert await asset_service.referenced_asset_ids(db_session, {referenced.id}) == {referenced.id}


async def test_a_design_whose_canvas_is_malformed_does_not_stop_the_pass(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The canvas readers are tolerant by design; a broken row must not leave the whole shop's
    abandoned uploads unswept for ever."""
    design = await _seed_design(db_session, uuid.uuid4())
    design.canvas_json = {"objects": "not a list"}
    asset = await _seed_asset(db_session, storage, age_days=31)
    await db_session.flush()

    result = await _sweep(db_session, storage)

    assert result.deleted == 1
    assert await db_session.get(UploadedAsset, asset.id) is None


async def test_every_saved_design_is_walked_not_only_the_first_chunk(
    db_session: AsyncSession, storage: LocalStorageBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keyset pagination is easy to get wrong in the direction that silently stops early — and
    stopping early here deletes a referenced asset. Shrink the chunk and hold the reference on the
    last page."""
    monkeypatch.setattr(asset_service, "_CANVAS_SCAN_CHUNK", 1)
    asset = await _seed_asset(db_session, storage, age_days=400)
    await _seed_design(db_session, uuid.uuid4())
    await _seed_design(db_session, uuid.uuid4())
    await _seed_design(db_session, asset.id)

    result = await _sweep(db_session, storage)

    assert result.deleted == 0
    assert await db_session.get(UploadedAsset, asset.id) is not None


async def test_every_frozen_order_line_is_walked_not_only_the_first_chunk(
    db_session: AsyncSession, storage: LocalStorageBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(asset_service, "_CANVAS_SCAN_CHUNK", 1)
    asset = await _seed_asset(db_session, storage, age_days=400)
    await _seed_order_item(db_session, design_json={"canvas_json": _image_canvas(uuid.uuid4())})
    await _seed_order_item(db_session, design_json={"canvas_json": _image_canvas(uuid.uuid4())})
    await _seed_order_item(db_session, design_json={"canvas_json": _image_canvas(asset.id)})

    result = await _sweep(db_session, storage)

    assert result.deleted == 0
    assert await db_session.get(UploadedAsset, asset.id) is not None


async def test_the_seeded_window_row_exists_so_a_fresh_shop_has_an_opinion_to_edit(
    db_session: AsyncSession,
) -> None:
    """Rule 4: the number is a row, and ``scripts/seed.py`` writes it. Asserted against the seed
    module rather than the database so it does not depend on the seed having been run."""
    from scripts.seed import _SETTINGS

    key = asset_service.GUEST_ASSET_RETENTION_DAYS_SETTING
    row = next((entry for entry in _SETTINGS if entry[0] == key), None)
    assert row is not None, "the retention window must ship as a Setting row"
    assert row[1] == "30"


async def test_nothing_is_swept_when_the_table_is_empty(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    assert await _sweep(db_session, storage) == asset_service.AssetSweepResult(
        considered=0, deleted=0, retained=0, objects_deleted=0
    )


async def test_the_candidate_set_is_scoped_by_the_select_not_by_the_walk(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """A sanity check on the join between the two halves: a referenced asset that is *inside* the
    window is not counted as considered, and an unreferenced one outside it is."""
    fresh = await _seed_asset(db_session, storage, age_days=1)
    await _seed_design(db_session, fresh.id)
    stale = await _seed_asset(db_session, storage, age_days=90)

    result = await _sweep(db_session, storage)

    assert result.considered == 1
    assert result.deleted == 1
    assert await db_session.get(UploadedAsset, stale.id) is None
    assert await db_session.get(UploadedAsset, fresh.id) is not None


async def test_the_orm_row_count_matches_what_the_result_reports(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    for _ in range(3):
        await _seed_asset(db_session, storage, age_days=31)
    before = len((await db_session.scalars(select(UploadedAsset))).all())

    result = await _sweep(db_session, storage)

    after = len((await db_session.scalars(select(UploadedAsset))).all())
    assert result.deleted == 3
    assert before - after == result.deleted
    assert result.swept is True
