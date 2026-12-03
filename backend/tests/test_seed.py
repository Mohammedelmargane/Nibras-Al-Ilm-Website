"""Seed script against the throwaway ``nibras_test`` database (task T7).

Exercises ``seed_all`` end to end on a rolled-back session: it produces a browsable,
Arabic-first catalogue (nested category tree; a product of every ``ProductType`` with images,
a valid price-tier ladder and variants), an ``admin`` user with a verifiable argon2 hash, and
the operational ``Setting`` rows — including ``inventory.low_stock_threshold``, which the T5
read layer bands availability against. Re-running the seed is idempotent (no duplicates).
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest
from app.core.config import settings
from app.core.security import verify_password
from app.core.svgclipart import NORMALISED_LONGEST_SIDE_MM
from app.models.catalogue import (
    Category,
    PriceTier,
    Product,
    ProductImage,
    ProductType,
    ProductVariant,
)
from app.models.commerce import (
    Coupon,
    DiscountType,
    ShippingRate,
    ShippingRateType,
    ShippingZone,
)
from app.models.configurator import ClipArt, DesignFont, StoleBase, StoleColour, VinylColor
from app.models.order import Order, OrderStatus, PaymentMethod, PaymentStatus
from app.models.setting import Setting
from app.models.template import DesignTemplate
from app.models.user import User, UserRole
from app.services import design_validation, preflight
from app.services.catalogue import LOW_STOCK_THRESHOLD_SETTING
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.svgLib.path import parse_path
from scripts.seed import ADMIN_EMAIL, ADMIN_PASSWORD, seed_all
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Seeding writes the pinned font binaries into storage (phase-7 T12).

    Pointed at a temp root so the suite never writes into the working ``./storage`` tree, and so
    the font test below can assert on exactly what this seed run produced.
    """
    root = tmp_path / "storage"
    monkeypatch.setattr(settings, "storage_local_root", str(root))
    return root


def _sha256_of(path: Path) -> str:
    """Sync file read, kept out of the async test bodies (ASYNC240)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def _count(db: AsyncSession, model) -> int:
    return await db.scalar(select(func.count()).select_from(model))


async def test_seed_builds_browsable_catalogue(db_session: AsyncSession) -> None:
    summary = await seed_all(db_session)
    assert (summary.categories, summary.products) == (5, 4)

    # Category tree nests: the root has children ordered by sort_order.
    root = await db_session.scalar(select(Category).where(Category.slug == "graduation-stoles"))
    assert root is not None and root.parent_id is None
    children = (
        await db_session.scalars(
            select(Category).where(Category.parent_id == root.id).order_by(Category.sort_order)
        )
    ).all()
    assert [c.slug for c in children] == ["configurable-stoles", "ready-made-stoles"]

    # One product of every ProductType, all active.
    products = (await db_session.scalars(select(Product))).all()
    assert {p.type for p in products} == set(ProductType)
    assert all(p.is_active for p in products)

    # Money columns are integers in minor units (never floats/None).
    for p in products:
        assert isinstance(p.base_price, int) and p.base_price > 0


async def test_seed_product_has_images_tiers_and_variants(db_session: AsyncSession) -> None:
    await seed_all(db_session)

    stole = await db_session.scalar(
        select(Product).where(Product.slug == "classic-graduation-stole")
    )
    assert stole is not None

    images = (
        await db_session.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == stole.id)
            .order_by(ProductImage.sort_order)
        )
    ).all()
    assert len(images) == 2
    # URLs are plain strings, never base64 (§13.3).
    assert all(img.url.startswith("http") and "base64" not in img.url for img in images)

    tiers = (
        await db_session.scalars(
            select(PriceTier).where(PriceTier.product_id == stole.id).order_by(PriceTier.min_qty)
        )
    ).all()
    assert len(tiers) == 3
    # Coherent ladder: ascending, non-overlapping, only the top tier open-ended.
    assert tiers[-1].max_qty is None
    assert all(isinstance(t.unit_price, int) for t in tiers)
    for lower, upper in zip(tiers, tiers[1:], strict=False):
        assert lower.max_qty is not None and lower.max_qty < upper.min_qty

    variants = (
        await db_session.scalars(
            select(ProductVariant).where(ProductVariant.product_id == stole.id)
        )
    ).all()
    # stock_qty spans in-stock / low / zero so T5 banding has all three cases to resolve.
    stocks = sorted(v.stock_qty for v in variants)
    assert stocks == [0, 3, 40]


async def test_seed_creates_admin_and_settings(db_session: AsyncSession) -> None:
    await seed_all(db_session)

    admin = await db_session.scalar(select(User).where(User.email == ADMIN_EMAIL))
    assert admin is not None
    assert admin.role == UserRole.admin
    assert admin.is_active
    # argon2 hash, not the plaintext — and it verifies.
    assert admin.password_hash != ADMIN_PASSWORD
    assert verify_password(admin.password_hash, ADMIN_PASSWORD)

    threshold = await db_session.scalar(
        select(Setting.value).where(Setting.key == LOW_STOCK_THRESHOLD_SETTING)
    )
    assert threshold is not None and int(threshold) >= 0


async def test_seed_creates_shipping_and_coupon(db_session: AsyncSession) -> None:
    from scripts.seed import DELIVERY_CITIES, OTHER_CITY_ZONE_CODE, PICKUP_ZONE_CODE

    summary = await seed_all(db_session)
    # One zone and one rate per city, plus "any other city" and in-store pickup (T42).
    expected = len(DELIVERY_CITIES) + 2
    assert (summary.shipping_zones, summary.shipping_rates, summary.coupons) == (
        expected,
        expected,
        1,
    )

    zones = {
        z.code: z
        for z in (
            await db_session.scalars(select(ShippingZone).options(selectinload(ShippingZone.rates)))
        ).all()
    }
    # Exactly one default zone (Q9), and it is "any other city".
    assert [code for code, z in zones.items() if z.is_default] == [OTHER_CITY_ZONE_CODE]

    # Every listed city answers to both of its names and carries one flat fee.
    for code, name_ar, name_en, _fee in DELIVERY_CITIES:
        city = zones[code]
        assert set(city.regions) == {name_ar, name_en}
        assert [r.rate_type for r in city.rates] == [ShippingRateType.flat]

    # In-store pickup is its own zone with no names, so it is never offered as a city (§10).
    pickup = zones[PICKUP_ZONE_CODE]
    assert pickup.regions == [] and not pickup.is_default
    assert [(r.rate_type, r.price) for r in pickup.rates] == [(ShippingRateType.pickup, 0)]
    # Money columns are integer minor units (never floats).
    assert all(isinstance(r.price, int) for z in zones.values() for r in z.rates)

    coupon = await db_session.scalar(select(Coupon).where(Coupon.code == "WELCOME10"))
    assert coupon is not None
    assert coupon.discount_type == DiscountType.percent and coupon.value == 10 and coupon.is_active


async def test_seed_creates_configurator_inventory(db_session: AsyncSession) -> None:
    summary = await seed_all(db_session)
    # 4 colours x 3 cuts, less the one pair the demo shop does not sell — the style x colour matrix
    # is what `stoles` counts now, not a colour count.
    assert (summary.stoles, summary.vinyl_colors, summary.fonts) == (11, 5, 4)
    assert summary.clip_art == 5

    # The §5.1 / §15 acceptance scenario: a dark stole whose allowed_methods excludes sublimation.
    dark = await db_session.scalar(
        select(StoleBase).join(StoleBase.colour).where(StoleColour.name_en == "Black")
    )
    assert dark is not None
    assert "sublimation" not in dark.allowed_methods and "vinyl" in dark.allowed_methods
    # Money is integer minor units; print area is integer millimetres (§2 / §5.4).
    assert isinstance(dark.base_price, int) and dark.base_price > 0
    assert all(
        isinstance(panel.print_area_width_mm, int) and isinstance(panel.print_area_height_mm, int)
        for panel in dark.style.panels
    )

    # At least one out-of-stock vinyl colour (stock_length_mm == 0 → greyed swatch, §5.1).
    vinyls = (await db_session.scalars(select(VinylColor))).all()
    assert any(v.stock_length_mm == 0 for v in vinyls)
    assert any(v.stock_length_mm > 0 for v in vinyls)
    assert all(isinstance(v.price_per_press, int) for v in vinyls)

    # Fonts span Arabic-supporting and Latin-only (the §5.7 filter). T7 ships the pinned binaries,
    # so every font now records the sha256 of its shipped .woff2 (§5.8 item 6 / ADR-001).
    fonts = (await db_session.scalars(select(DesignFont))).all()
    assert any(f.supports_arabic for f in fonts)
    assert any(not f.supports_arabic for f in fonts)
    _HEX = set("0123456789abcdef")
    assert all(
        f.file_sha256 is not None and len(f.file_sha256) == 64 and set(f.file_sha256) <= _HEX
        for f in fonts
    )


async def test_seed_writes_font_binaries_into_storage(
    db_session: AsyncSession, isolated_storage: Path
) -> None:
    """The seeded families live in storage, where the render tier resolves them (T12, Q18).

    Before T12 the rows pointed at a URL nothing had ever written to, and the binaries existed only
    as local files — so a seeded font resolved on a host that happened to carry the bundle and
    nowhere else, and a shop-uploaded one resolved nowhere at all. Both now come from the same
    place, addressed by the same kind of key, verified against the same hash.
    """
    await seed_all(db_session)

    fonts = (await db_session.scalars(select(DesignFont))).all()
    assert fonts
    for font in fonts:
        assert font.storage_key is not None, f"{font.family_name} records no storage key"
        stored = isolated_storage / font.storage_key
        assert stored.is_file(), f"{font.family_name}: nothing stored at {font.storage_key}"
        # §5.8-6: the bytes in storage ARE the binary whose hash the row records.
        assert _sha256_of(stored) == font.file_sha256
        # And the URL the editor fetches addresses that same object.
        assert font.file_path.endswith(font.storage_key)

    # Rule-4 config Setting rows: the vinyl-colour cap (Q8), the bilingual disabled reasons (Q9),
    # the Phase-3 pricing rates (Q4), and the Phase-4 sublimation output calibration (T7/Q5).
    keys = {
        "configurator.max_vinyl_colors",
        "configurator.method_disabled_reason.sublimation.ar",
        "configurator.method_disabled_reason.sublimation.en",
        "configurator.method_disabled_reason.vinyl.ar",
        "configurator.method_disabled_reason.vinyl.en",
        "pricing.method_surcharge.sublimation",
        "pricing.method_surcharge.vinyl",
        "pricing.setup_fee",
        # §4's last term. Ships at 0 — "the shop does not sell rush" — so what is asserted here is
        # that the row *exists* for the shop to set, not that the platform picked a price.
        "pricing.rush_fee",
        "production.sublimation.bleed_mm",
        "production.sublimation.correction.swatches",
        "production.vinyl.mirror_cut",
        "production.vinyl.registration_mark_size_mm",
        "production.vinyl.registration_mark_inset_mm",
        "production.document_font",
        "notifications.proof_reminder_hours",
        "inventory.vinyl_waste_margin_mm",
        "inventory.vinyl_low_stock_mm",
        "notifications.low_stock_recipient",
        "personalization.max_fields",
        "personalization.max_rows",
        "personalization.max_cell_length",
    } | {
        f"production.sublimation.correction.{channel}_{kind}"
        for channel in ("r", "g", "b")
        for kind in ("gain", "offset")
    }
    rows = (await db_session.scalars(select(Setting).where(Setting.key.in_(keys)))).all()
    assert {row.key for row in rows} == keys
    cap = await db_session.scalar(
        select(Setting.value).where(Setting.key == "configurator.max_vinyl_colors")
    )
    assert cap is not None and int(cap) == 4

    # The §6 sublimation correction table ships **identity** — "no calibration measured yet", not
    # "this press needs none" — so a transfer is correct-by-construction before anyone calibrates.
    bleed = await db_session.scalar(
        select(Setting.value).where(Setting.key == "production.sublimation.bleed_mm")
    )
    assert bleed is not None and float(bleed) == 3.0
    swatches = await db_session.scalar(
        select(Setting.value).where(Setting.key == "production.sublimation.correction.swatches")
    )
    assert swatches is not None and json.loads(swatches) == {}

    # Heat-transfer vinyl is cut mirrored and pressed face-down, so mirroring ships **on**; a shop
    # using adhesive vinyl flips this row rather than editing code (§6, Rule 4).
    mirror = await db_session.scalar(
        select(Setting.value).where(Setting.key == "production.vinyl.mirror_cut")
    )
    assert mirror == "true"

    # The §11 alert recipient ships **empty** (phase-7 D25), unlike the demo bank details above: a
    # made-up number here would dispatch real WhatsApp messages to whoever owns it. Empty means the
    # alert degrades to the dashboard banner, which needs no recipient.
    recipient = await db_session.scalar(
        select(Setting.value).where(Setting.key == "notifications.low_stock_recipient")
    )
    assert recipient == ""


async def test_seed_is_idempotent(db_session: AsyncSession) -> None:
    idempotent_models = (
        Category,
        Product,
        ProductVariant,
        ProductImage,
        PriceTier,
        Setting,
        ShippingZone,
        ShippingRate,
        Coupon,
        StoleBase,
        VinylColor,
        DesignFont,
        ClipArt,
    )
    first = await seed_all(db_session)
    counts_after_first = {model: await _count(db_session, model) for model in idempotent_models}

    second = await seed_all(db_session)
    counts_after_second = {model: await _count(db_session, model) for model in idempotent_models}

    assert counts_after_first == counts_after_second
    assert (first.categories, first.products) == (second.categories, second.products)
    # Exactly one admin row, not a duplicate per run.
    assert await _count(db_session, User) == 1


async def test_seed_clip_art_is_normalised_manufacturable_geometry(
    db_session: AsyncSession,
) -> None:
    """The seeded marks go through the *same* sanitiser an admin upload does.

    So the starter library is not a special case: each row carries closed contours in millimetres,
    its bounding box at the origin and its longest side at the canonical size — the contract the
    validator and the renderer will read (phase-5 T4/T5). Asserted by re-parsing the stored path
    (CONVENTIONS §7), never by inspecting the string.
    """
    await seed_all(db_session)
    marks = (await db_session.scalars(select(ClipArt))).all()
    assert len(marks) == 5
    assert any(m.category == "graduation" for m in marks)

    for mark in marks:
        assert mark.name_ar and mark.name_en and mark.name_ar != mark.name_en  # bilingual (§12)
        assert mark.is_active

        recording = RecordingPen()
        parse_path(mark.svg_path, recording)
        assert recording.value, mark.name_en
        # Every contour closed — a cutter cuts contours (§6).
        assert [op for op, _ in recording.value if op == "endPath"] == [], mark.name_en
        assert recording.value[-1][0] == "closePath", mark.name_en

        pen = BoundsPen(None)
        recording.replay(pen)
        x_min, y_min, x_max, y_max = pen.bounds
        # Tolerances are the emitted path's own 3-decimal precision: coordinates round outward by
        # at most half a micrometre, which no press or cutter can resolve.
        assert (x_min, y_min) == pytest.approx((0.0, 0.0), abs=1e-3), mark.name_en
        # Integer mm extents that contain the ink (rounded up, never under-reporting it).
        assert isinstance(mark.view_width_mm, int) and isinstance(mark.view_height_mm, int)
        assert x_max <= mark.view_width_mm + 1e-3, mark.name_en
        assert y_max <= mark.view_height_mm + 1e-3, mark.name_en
        assert max(mark.view_width_mm, mark.view_height_mm) == NORMALISED_LONGEST_SIDE_MM
        assert len(mark.content_sha256) == 64


async def test_seeded_templates_are_loadable_designs(db_session: AsyncSession) -> None:
    """Every seeded template validates — a demo row a customer cannot load is a broken demo.

    This is the check that matters for the seed's templates, because their geometry is *derived*
    from the stole's panel rows rather than typed in: it runs the real §13.1 validator, which
    measures the shaped text through the production renderer and asks whether the ink fits the
    platen (CONVENTIONS §6). A platen the shop re-measures, or a font size nudged here, fails
    loudly instead of shipping a template that answers 422 the moment it is clicked.
    """
    summary = await seed_all(db_session)
    assert summary.templates == 3

    templates = (await db_session.scalars(select(DesignTemplate))).all()
    assert len(templates) == 3
    assert {t.method.value for t in templates} == {"sublimation", "vinyl"}
    # Bilingual, categorised, sorted catalogue content (§12, §11) — and no thumbnail invented for
    # artwork the shop has not supplied.
    assert all(t.name_ar and t.name_en and t.category for t in templates)
    assert sorted(t.sort_order for t in templates) == [0, 1, 2]
    assert all(t.thumbnail_url is None for t in templates)

    for template in templates:
        # Raises DesignValidationError with a specific code if the template could not be loaded.
        await design_validation.validate_design(
            db_session,
            stole_base_id=template.stole_base_id,
            method=template.method,
            canvas_json=template.canvas_json,
        )


async def test_seeded_upload_variants_carry_their_printed_size(db_session: AsyncSession) -> None:
    """§9's "effective DPI **at the ordered size**" needs millimetres, and they live on the row.

    Phase-7 D12: the printed size is a property of the variant that names it, carried in the
    existing ``attributes`` JSONB. This test is the thing standing between that and a Rule-4
    violation — the moment the dimensions are not readable here, the only way ``PreflightService``
    can know that A4 is 210×297 is a hardcoded SKU branch, which is exactly what Rule 4 forbids.

    It also pins the *reader*, not just the data: ``preflight.ordered_size`` is what the DPI check
    actually calls, so a seed that stored the numbers under different keys would still fail.
    """
    await seed_all(db_session)

    variants = (
        await db_session.scalars(
            select(ProductVariant).where(ProductVariant.sku.like("PRINT-UPLOAD-%"))
        )
    ).all()
    assert len(variants) == 3

    sizes = {v.sku: preflight.ordered_size(v) for v in variants}
    assert sizes == {
        "PRINT-UPLOAD-A4": (210.0, 297.0),
        "PRINT-UPLOAD-A3": (297.0, 420.0),
        "PRINT-UPLOAD-A2": (420.0, 594.0),
    }
    # The display labels the storefront already rendered are untouched — the numbers were added
    # beside them, not instead of them (§12).
    assert all(v.attributes.get("size_ar") and v.attributes.get("size_en") for v in variants)


async def test_seed_creates_the_preflight_thresholds(db_session: AsyncSession) -> None:
    """Rule 4: every §9 threshold is a row, so the shop recalibrates without a deploy."""
    await seed_all(db_session)
    keys = {
        preflight.WARN_DPI_SETTING,
        preflight.EXPECTED_PAGES_SETTING,
        preflight.THUMBNAIL_MAX_PX_SETTING,
    }
    rows = (await db_session.scalars(select(Setting).where(Setting.key.in_(keys)))).all()
    assert {row.key for row in rows} == keys
    # Every row carries a description: these are edited by shop staff, not by whoever wrote them.
    assert all(row.description for row in rows)
    # And the seeded values are the ones the code falls back to, so a fresh database and a database
    # whose rows were deleted behave identically.
    assert await preflight.warn_dpi(db_session) == 300.0
    assert await preflight.expected_pages(db_session) == 1


# --- Re-seeding a configured shop (T30) ---------------------------------------------------------
# `make seed` assigns every column it writes on every run. That is what lets it *repair* a row and,
# more importantly, add a key a new release introduced — four keys are missing from any database
# seeded before T25 for exactly that reason, and `docs/LAUNCH_SETTINGS.md` tells the shop to seed to
# materialise them. The same assignment is what discards a measured platen ceiling or a colour
# calibration. These pin both halves of the fix: an opt-in that keeps values, and a content-based
# refusal that protects everything else.


async def test_re_seeding_overwrites_a_measured_setting_by_default(db_session) -> None:
    """The hazard, asserted rather than described — and the default is deliberately unchanged.

    A demo reset has to be a reset, and every fixture in this suite re-seeds to a known state.
    """
    await seed_all(db_session)
    row = await db_session.get(Setting, "configurator.min_vinyl_stroke_mm")
    row.value = "0.8"  # the shop measures its cutter
    await db_session.flush()

    await seed_all(db_session)
    assert (await db_session.get(Setting, "configurator.min_vinyl_stroke_mm")).value == "0"


async def test_keep_settings_materialises_a_new_key_without_touching_the_measured_one(
    db_session,
) -> None:
    """The shape a configured shop needs: add what is missing, keep what was measured.

    This is the workflow `LAUNCH_SETTINGS.md` prescribes — seed to pick up keys a release added —
    made safe. The description is still refreshed, because it is documentation shipped with the
    code rather than shop content.
    """
    await seed_all(db_session)
    measured = await db_session.get(Setting, "configurator.min_vinyl_stroke_mm")
    measured.value = "0.8"
    measured.description = "stale text from an older release"
    # A key the database is missing, exactly as `pricing.rush_fee` was before T25.
    await db_session.delete(await db_session.get(Setting, "pricing.rush_fee"))
    await db_session.flush()

    await seed_all(db_session, keep_settings=True)

    kept = await db_session.get(Setting, "configurator.min_vinyl_stroke_mm")
    assert kept.value == "0.8", "a measured value must survive a materialising seed"
    assert kept.description != "stale text from an older release", "the docs half still refreshes"
    created = await db_session.get(Setting, "pricing.rush_fee")
    assert created is not None and created.value == "0", "a missing key is created at its default"


async def test_keep_settings_changes_nothing_else_about_the_seed(db_session) -> None:
    """It is a settings flag, not a mode: the catalogue is demo data and is written either way."""
    first = await seed_all(db_session)
    second = await seed_all(db_session, keep_settings=True)
    assert (first.products, first.variants, first.settings) == (
        second.products,
        second.variants,
        second.settings,
    )


async def test_the_guard_refuses_a_database_that_holds_orders(db_session, monkeypatch) -> None:
    """Content-based, because the name guard is a proxy a real deployment breaks.

    `.env.example` ships `DATABASE_URL=…/nibras_dev`, so the database on the shop's own VPS is
    plausibly called `nibras_dev` — and `_dev` passes `_confirm_target` **silently**. Seeding there
    resets every price, the stock levels §11 tracks, the product copy edited in the admin UI and the
    admin password. RUNBOOK line 372 already says "never over real data"; this is the script
    enforcing its own rule.
    """
    from scripts.seed import _assert_not_real_data

    await seed_all(db_session)
    # No orders yet: the guard passes and says nothing.
    await _assert_not_real_data(db_session, over_real_data=False)

    db_session.add(
        Order(
            order_number="NB-2026-9001",
            customer_name="سيف",
            customer_phone="0910000000",
            status=OrderStatus.awaiting_payment,
            payment_method=PaymentMethod.bank_transfer,
            payment_status=PaymentStatus.pending,
            grand_total=1,
        )
    )
    await db_session.flush()

    with pytest.raises(SystemExit) as exit_info:
        await _assert_not_real_data(db_session, over_real_data=False)
    assert exit_info.value.code == 1

    # …and the override is the way through, deliberately separate from `--yes`.
    await _assert_not_real_data(db_session, over_real_data=True)


# --- The templates the shop ships must be buildable (T31) ---------------------------------------


async def test_every_seeded_template_survives_the_round_trip_the_editor_puts_it_through(
    db_session,
) -> None:
    """The shape the browser actually sends — which is not the shape the row stores.

    `test_seed_templates_are_loadable_designs` above already validates every stored canvas, and its
    docstring promises it stops the seed "shipping a template that answers 422 the moment it is
    clicked". It passed throughout the sixteen days every template did exactly that (2026-08-27 →
    2026-09-12), because the editor does not send the stored row: it enlivens it through
    `loadFromJSON`, which fills in Fabric's own defaults for keys the row omits — for a text object
    `strokeWidth: 1` with `stroke: null` — and sends *that* to the live quote. The validator read a
    width with no colour as a painted stroke and refused it.

    So this asserts the *other* shape, and it is the one worth having: a template is only usable if
    what comes back out of Fabric validates.
    """
    await seed_all(db_session)
    templates = (await db_session.scalars(select(DesignTemplate))).all()
    assert templates, "no templates seeded — this test would pass on an empty set"

    for template in templates:
        enlivened = copy.deepcopy(template.canvas_json)
        for obj in enlivened["objects"]:
            obj.setdefault("strokeWidth", 1)
            obj.setdefault("stroke", None)
        # Raises DesignValidationError with a specific code if the loaded design cannot be quoted.
        await design_validation.validate_design(
            db_session,
            stole_base_id=template.stole_base_id,
            method=template.method,
            canvas_json=enlivened,
        )
