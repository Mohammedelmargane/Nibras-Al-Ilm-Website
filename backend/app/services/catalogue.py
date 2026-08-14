"""Catalogue read service (SPEC §3, §12) — web-agnostic; routers stay thin.

Runs the async ORM queries, resolves bilingual fields for the requested locale (with graceful
fallback, SPEC §12), and returns the public Pydantic schemas. No pricing math (Rule 2); money
is passed through as integer minor units. Inventory is exposed only as a derived
``availability`` band computed against a ``Setting``-driven threshold (Rule 4 — the threshold
is a DB row, not a code constant).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.catalogue import (
    Category,
    Product,
    ProductImage,
    ProductVariant,
)
from app.models.setting import Setting
from app.schemas.catalogue import (
    Availability,
    CategoryNode,
    CategoryRef,
    Locale,
    PriceTierOut,
    ProductDetail,
    ProductImageOut,
    ProductListResponse,
    ProductSummary,
    PublicVariantOut,
)

# The ``Setting`` key holding the low-stock threshold used to derive variant availability.
# It is a DB row (seeded in T7); when absent the threshold is 0 and the "low_stock" band
# collapses (only in/out of stock) — no hardcoded business threshold (Rule 4).
LOW_STOCK_THRESHOLD_SETTING = "inventory.low_stock_threshold"


def _pick(ar: str | None, en: str | None, locale: str) -> str | None:
    """Resolve a bilingual pair for ``locale`` with fallback to the other locale (SPEC §12)."""
    primary, secondary = (ar, en) if locale == "ar" else (en, ar)
    return primary if primary else secondary


def _availability(stock_qty: int, threshold: int) -> Availability:
    """Band a raw stock count so the exact number is never exposed (SPEC §13)."""
    if stock_qty <= 0:
        return "out_of_stock"
    if stock_qty <= threshold:
        return "low_stock"
    return "in_stock"


def _image_out(image: ProductImage, locale: str) -> ProductImageOut:
    return ProductImageOut(
        id=image.id,
        url=image.url,
        alt=_pick(image.alt_ar, image.alt_en, locale),
        sort_order=image.sort_order,
    )


def _variant_out(variant: ProductVariant, threshold: int) -> PublicVariantOut:
    return PublicVariantOut(
        id=variant.id,
        sku=variant.sku,
        attributes=variant.attributes,
        price_delta=variant.price_delta,
        availability=_availability(variant.stock_qty, threshold),
    )


def _category_ref(category: Category, locale: str) -> CategoryRef:
    return CategoryRef(
        id=category.id,
        slug=category.slug,
        name=_pick(category.name_ar, category.name_en, locale) or category.slug,
    )


def _product_summary(product: Product, locale: str) -> ProductSummary:
    images = sorted(product.images, key=lambda i: (i.sort_order, i.id))
    return ProductSummary(
        id=product.id,
        slug=product.slug,
        name=_pick(product.name_ar, product.name_en, locale) or product.slug,
        type=product.type.value,
        base_price=product.base_price,
        images=[_image_out(image, locale) for image in images],
    )


async def _low_stock_threshold(db: AsyncSession) -> int:
    """Read the low-stock threshold from ``Setting``; 0 when unset or unparseable (Rule 4)."""
    value = await db.scalar(select(Setting.value).where(Setting.key == LOW_STOCK_THRESHOLD_SETTING))
    if value is None:
        return 0
    try:
        return int(value)
    except ValueError:
        return 0


async def get_category_tree(db: AsyncSession, locale: Locale) -> list[CategoryNode]:
    """The full category tree, ordered by ``sort_order`` then ``id`` (SPEC §3)."""
    result = await db.execute(select(Category).order_by(Category.sort_order, Category.id))
    categories = result.scalars().all()

    nodes: dict[int, CategoryNode] = {
        c.id: CategoryNode(
            id=c.id,
            slug=c.slug,
            name=_pick(c.name_ar, c.name_en, locale) or c.slug,
            image_url=c.image_url,
            sort_order=c.sort_order,
            children=[],
        )
        for c in categories
    }
    roots: list[CategoryNode] = []
    # ``categories`` is already sort-ordered, so children append in order.
    for c in categories:
        node = nodes[c.id]
        parent = nodes.get(c.parent_id) if c.parent_id is not None else None
        if parent is None:
            roots.append(node)
        else:
            parent.children.append(node)
    return roots


async def list_products_in_category(
    db: AsyncSession, slug: str, locale: Locale
) -> ProductListResponse | None:
    """Active products in the category identified by ``slug``; ``None`` when it is unknown."""
    category = await db.scalar(select(Category).where(Category.slug == slug))
    if category is None:
        return None

    result = await db.execute(
        select(Product)
        .where(Product.category_id == category.id, Product.is_active.is_(True))
        .order_by(Product.id)
        .options(selectinload(Product.images))
    )
    products = result.scalars().all()
    return ProductListResponse(
        category=_category_ref(category, locale),
        locale=locale,
        products=[_product_summary(p, locale) for p in products],
    )


async def get_product_detail(db: AsyncSession, slug: str, locale: Locale) -> ProductDetail | None:
    """A single active product with images, variants and price tiers; ``None`` when unknown."""
    product = await db.scalar(
        select(Product)
        .where(Product.slug == slug, Product.is_active.is_(True))
        .options(
            selectinload(Product.images),
            selectinload(Product.variants),
            selectinload(Product.price_tiers),
            selectinload(Product.category),
        )
    )
    if product is None:
        return None

    threshold = await _low_stock_threshold(db)
    images = sorted(product.images, key=lambda i: (i.sort_order, i.id))
    variants = sorted(product.variants, key=lambda v: v.id)
    tiers = sorted(product.price_tiers, key=lambda t: (t.min_qty, t.id))

    return ProductDetail(
        id=product.id,
        slug=product.slug,
        name=_pick(product.name_ar, product.name_en, locale) or product.slug,
        description=_pick(product.description_ar, product.description_en, locale),
        type=product.type.value,
        base_price=product.base_price,
        is_active=product.is_active,
        meta_title=_pick(product.meta_title_ar, product.meta_title_en, locale),
        meta_description=_pick(product.meta_description_ar, product.meta_description_en, locale),
        category=_category_ref(product.category, locale),
        images=[_image_out(image, locale) for image in images],
        variants=[_variant_out(variant, threshold) for variant in variants],
        price_tiers=[
            PriceTierOut(id=t.id, min_qty=t.min_qty, max_qty=t.max_qty, unit_price=t.unit_price)
            for t in tiers
        ],
        locale=locale,
    )
