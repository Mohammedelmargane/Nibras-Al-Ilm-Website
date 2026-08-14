"""Seed script — a browsable Arabic-first demo shop (SPEC §16, task T7).

Populates the Phase-1 catalogue so the storefront (T9), admin UI (T10) and the T11
acceptance walkthrough have realistic data: a bilingual category tree, one product of every
``ProductType`` (``standard`` / ``upload`` / ``configurable``) with images, price tiers and
variants, an ``admin`` user, and the operational ``Setting`` rows.

Design notes / Hard Rules:
- **Money is integer minor units (dirham), never floats (§2).** Prices are declared in whole
  LYD here and converted with ``_dirham`` using ``settings.currency_minor_unit_scale`` — the
  single source of truth for the scale; no literal ``1000`` and no ``float`` arithmetic.
- **Business values are data, not code (Rule 4).** This file is where seed literals live; it
  writes them into ``Setting`` / catalogue rows. Application code reads the rows, never these
  constants. In particular it seeds ``inventory.low_stock_threshold`` — the exact key T5's
  ``services/catalogue.py`` reads to band variant availability.
- **Arabic is primary (Rule 5).** Every ``*_ar`` field is the real content; ``*_en`` is the
  secondary translation.
- **Image URLs are plain strings, never base64 (§13.3).** They point under
  ``settings.storage_local_base_url``; the demo assets need not exist for the data to be valid.
- No pricing math (Rule 2) — price-tier rows are stored data only.

Idempotent: parents are get-or-created by natural key (``slug`` / ``email`` / ``key``) and a
product's children (images, tiers, variants) are replaced wholesale, so ``make seed`` can be
run repeatedly without duplicating rows or tripping a unique constraint.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from decimal import Decimal

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.security import hash_password
from app.db.session import SessionLocal, engine
from app.models.catalogue import (
    Category,
    PriceTier,
    Product,
    ProductImage,
    ProductType,
    ProductVariant,
)
from app.models.setting import Setting
from app.models.user import User, UserRole
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger("seed")

# Admin credentials — overridable from the environment; the defaults are dev-only and are
# echoed on completion so an operator can log in immediately.
ADMIN_EMAIL = os.environ.get("SEED_ADMIN_EMAIL", "admin@nibras.ly")
ADMIN_PASSWORD = os.environ.get("SEED_ADMIN_PASSWORD", "changeme-admin")

_MEDIA = settings.storage_local_base_url.rstrip("/")


def _dirham(lyd: Decimal | int | str) -> int:
    """Convert a whole/decimal LYD amount to integer dirham (minor units).

    Uses ``settings.currency_minor_unit_scale`` — never a hardcoded scale — and stays in
    ``Decimal`` so no float ever touches a money value (§2).
    """
    return int(Decimal(lyd) * settings.currency_minor_unit_scale)


@dataclass
class SeedSummary:
    categories: int
    products: int
    variants: int
    images: int
    price_tiers: int
    settings: int
    admin_email: str


# --- Setting rows (operational config; Rule 4) -------------------------------------------
# Value is a string (the column is Text); consumers parse as needed.
_SETTINGS: list[tuple[str, str, str]] = [
    ("currency.code", settings.currency_code, "ISO currency code for displayed prices."),
    (
        "currency.minor_unit_scale",
        str(settings.currency_minor_unit_scale),
        "Minor units per major unit: 1 LYD = 1000 dirham. Prices are stored in dirham.",
    ),
    ("tax.rate_percent", "0", "Sales-tax rate as a percentage; Libya applies no general VAT."),
    ("tax.vat_number", "LY-000000000", "Registered tax identifier shown on invoices."),
    (
        "shop.hours",
        "السبت-الخميس ٩ص-٦م / Sat-Thu 9:00-18:00",
        "Human-readable opening hours (bilingual).",
    ),
    (
        "inventory.low_stock_threshold",
        "5",
        "At or below this stock_qty a variant is banded 'low_stock' (0 = only in/out).",
    ),
]


async def _upsert_setting(db: AsyncSession, key: str, value: str, description: str) -> None:
    row = await db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value, description=description))
    else:
        row.value = value
        row.description = description


async def _get_or_create_category(
    db: AsyncSession,
    *,
    slug: str,
    name_ar: str,
    name_en: str,
    sort_order: int,
    parent: Category | None,
) -> Category:
    row = await db.scalar(select(Category).where(Category.slug == slug))
    if row is None:
        row = Category(slug=slug)
        db.add(row)
    row.name_ar = name_ar
    row.name_en = name_en
    row.sort_order = sort_order
    row.parent_id = parent.id if parent else None
    await db.flush()
    return row


async def _get_or_create_product(
    db: AsyncSession,
    *,
    slug: str,
    category: Category,
    type_: ProductType,
    name_ar: str,
    name_en: str,
    description_ar: str,
    description_en: str,
    base_price_lyd: Decimal | int,
) -> Product:
    row = await db.scalar(select(Product).where(Product.slug == slug))
    if row is None:
        row = Product(slug=slug)
        db.add(row)
    row.category_id = category.id
    row.type = type_
    row.name_ar = name_ar
    row.name_en = name_en
    row.description_ar = description_ar
    row.description_en = description_en
    row.base_price = _dirham(base_price_lyd)
    row.is_active = True
    row.meta_title_ar = name_ar
    row.meta_title_en = name_en
    row.meta_description_ar = description_ar
    row.meta_description_en = description_en
    await db.flush()
    return row


async def _replace_images(
    db: AsyncSession, product: Product, images: list[tuple[str, str, str]]
) -> int:
    """Replace a product's images. ``images`` = (filename, alt_ar, alt_en)."""
    await db.execute(delete(ProductImage).where(ProductImage.product_id == product.id))
    for sort_order, (filename, alt_ar, alt_en) in enumerate(images):
        db.add(
            ProductImage(
                product_id=product.id,
                url=f"{_MEDIA}/seed/{filename}",
                alt_ar=alt_ar,
                alt_en=alt_en,
                sort_order=sort_order,
            )
        )
    return len(images)


async def _replace_tiers(
    db: AsyncSession, product: Product, tiers: list[tuple[int, int | None, Decimal | int]]
) -> int:
    """Replace a product's price-tier ladder. ``tiers`` = (min_qty, max_qty, unit_price_lyd).

    The caller supplies a coherent, non-overlapping ladder with only the final tier
    open-ended (max_qty=None) — the same shape T6's admin validator enforces.
    """
    await db.execute(delete(PriceTier).where(PriceTier.product_id == product.id))
    for min_qty, max_qty, unit_price_lyd in tiers:
        db.add(
            PriceTier(
                product_id=product.id,
                min_qty=min_qty,
                max_qty=max_qty,
                unit_price=_dirham(unit_price_lyd),
            )
        )
    return len(tiers)


async def _replace_variants(
    db: AsyncSession,
    product: Product,
    variants: list[tuple[str, dict, Decimal | int, int]],
) -> int:
    """Replace a product's variants. ``variants`` = (sku, attributes, price_delta_lyd, stock)."""
    await db.execute(delete(ProductVariant).where(ProductVariant.product_id == product.id))
    for sku, attributes, price_delta_lyd, stock_qty in variants:
        db.add(
            ProductVariant(
                product_id=product.id,
                sku=sku,
                attributes=attributes,
                price_delta=_dirham(price_delta_lyd),
                stock_qty=stock_qty,
            )
        )
    return len(variants)


async def _upsert_admin(db: AsyncSession) -> None:
    row = await db.scalar(select(User).where(User.email == ADMIN_EMAIL))
    if row is None:
        row = User(email=ADMIN_EMAIL)
        db.add(row)
    row.full_name = "مدير المتجر"
    row.phone = "+218000000000"
    row.is_active = True
    row.password_hash = hash_password(ADMIN_PASSWORD)
    row.role = UserRole.admin
    await db.flush()


async def seed_all(db: AsyncSession) -> SeedSummary:
    """Populate the demo catalogue. Idempotent; runs in the caller's transaction."""
    # --- Settings ------------------------------------------------------------------------
    for key, value, description in _SETTINGS:
        await _upsert_setting(db, key, value, description)

    # --- Admin user ----------------------------------------------------------------------
    await _upsert_admin(db)

    # --- Category tree -------------------------------------------------------------------
    stoles = await _get_or_create_category(
        db,
        slug="graduation-stoles",
        name_ar="أوشحة التخرج",
        name_en="Graduation Stoles",
        sort_order=0,
        parent=None,
    )
    stoles_configurable = await _get_or_create_category(
        db,
        slug="configurable-stoles",
        name_ar="أوشحة قابلة للتصميم",
        name_en="Customisable Stoles",
        sort_order=0,
        parent=stoles,
    )
    stoles_ready = await _get_or_create_category(
        db,
        slug="ready-made-stoles",
        name_ar="أوشحة جاهزة",
        name_en="Ready-made Stoles",
        sort_order=1,
        parent=stoles,
    )
    printing = await _get_or_create_category(
        db,
        slug="custom-printing",
        name_ar="طباعة حسب الطلب",
        name_en="Custom Printing",
        sort_order=1,
        parent=None,
    )
    accessories = await _get_or_create_category(
        db,
        slug="accessories",
        name_ar="إكسسوارات",
        name_en="Accessories",
        sort_order=2,
        parent=None,
    )

    # --- Products (one of each ProductType) ---------------------------------------------
    n_variants = n_images = n_tiers = 0

    # configurable — designed in the browser (Phase 3); a display base_price hint only.
    configurable = await _get_or_create_product(
        db,
        slug="custom-graduation-stole",
        category=stoles_configurable,
        type_=ProductType.configurable,
        name_ar="وشاح تخرج قابل للتصميم",
        name_en="Custom Graduation Stole",
        description_ar="صمّم وشاح تخرجك بالكامل: اختر اللون، أضف الاسم والشعار بالخط العربي.",
        description_en="Design your own graduation stole: pick a colour, add a name and logo.",
        base_price_lyd=120,
    )
    n_images += await _replace_images(
        db,
        configurable,
        [("custom-stole-front.webp", "وشاح تخرج قابل للتصميم", "Custom graduation stole")],
    )
    n_tiers += await _replace_tiers(
        db,
        configurable,
        [(1, 9, 120), (10, 49, 105), (50, None, 90)],
    )

    # upload — customer supplies finished artwork.
    upload = await _get_or_create_product(
        db,
        slug="print-your-design",
        category=printing,
        type_=ProductType.upload,
        name_ar="طباعة تصميم جاهز",
        name_en="Print Your Design",
        description_ar="ارفع تصميمك الجاهز (PDF أو PNG) واختر الكمية وسنطبعه على الوشاح.",
        description_en="Upload your finished artwork (PDF or PNG), choose a quantity, we print it.",
        base_price_lyd=95,
    )
    n_images += await _replace_images(
        db,
        upload,
        [("upload-order.webp", "طباعة تصميم جاهز", "Print your uploaded design")],
    )
    n_tiers += await _replace_tiers(
        db,
        upload,
        [(1, 19, 95), (20, None, 80)],
    )

    # standard #1 — ready-made stole with colour variants spanning in/low/out of stock.
    ready_stole = await _get_or_create_product(
        db,
        slug="classic-graduation-stole",
        category=stoles_ready,
        type_=ProductType.standard,
        name_ar="وشاح تخرج كلاسيكي",
        name_en="Classic Graduation Stole",
        description_ar="وشاح تخرج جاهز بخامة ساتان فاخرة، متوفر بعدة ألوان.",
        description_en="A ready-made satin graduation stole, available in several colours.",
        base_price_lyd=75,
    )
    n_images += await _replace_images(
        db,
        ready_stole,
        [
            ("classic-stole-navy.webp", "وشاح كلاسيكي كحلي", "Classic stole, navy"),
            ("classic-stole-gold.webp", "وشاح كلاسيكي ذهبي", "Classic stole, gold"),
        ],
    )
    n_variants += await _replace_variants(
        db,
        ready_stole,
        [
            ("STOLE-CLS-NAVY", {"color_ar": "كحلي", "color_en": "Navy"}, 0, 40),
            ("STOLE-CLS-GOLD", {"color_ar": "ذهبي", "color_en": "Gold"}, 5, 3),
            ("STOLE-CLS-MAROON", {"color_ar": "عنابي", "color_en": "Maroon"}, 0, 0),
        ],
    )
    n_tiers += await _replace_tiers(
        db,
        ready_stole,
        [(1, 9, 75), (10, 49, 68), (50, None, 60)],
    )

    # standard #2 — accessory, single variant.
    cap = await _get_or_create_product(
        db,
        slug="graduation-cap",
        category=accessories,
        type_=ProductType.standard,
        name_ar="قبعة تخرج",
        name_en="Graduation Cap",
        description_ar="قبعة تخرج كلاسيكية مع شرابة قابلة للتبديل.",
        description_en="A classic graduation cap with a movable tassel.",
        base_price_lyd=45,
    )
    n_images += await _replace_images(
        db,
        cap,
        [("graduation-cap.webp", "قبعة تخرج", "Graduation cap")],
    )
    n_variants += await _replace_variants(
        db,
        cap,
        [("CAP-STD-BLACK", {"color_ar": "أسود", "color_en": "Black"}, 0, 60)],
    )

    await db.flush()

    return SeedSummary(
        categories=5,
        products=4,
        variants=n_variants,
        images=n_images,
        price_tiers=n_tiers,
        settings=len(_SETTINGS),
        admin_email=ADMIN_EMAIL,
    )


async def main() -> None:
    configure_logging(settings.log_level)
    async with SessionLocal() as db:
        summary = await seed_all(db)
        await db.commit()
    await engine.dispose()

    log.info(
        "seed.complete",
        categories=summary.categories,
        products=summary.products,
        variants=summary.variants,
        images=summary.images,
        price_tiers=summary.price_tiers,
        settings=summary.settings,
    )
    # Printed (not logged) so the reminder text never routes through the redacting logger.
    print(
        f"Seed complete. Admin login: {summary.admin_email} "
        f"(password from SEED_ADMIN_PASSWORD, dev default 'changeme-admin')."
    )


if __name__ == "__main__":
    asyncio.run(main())
