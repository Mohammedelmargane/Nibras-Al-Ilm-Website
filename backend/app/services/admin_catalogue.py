"""Admin catalogue write service (SPEC §11, §4) — web-agnostic; the router stays thin.

Runs the ORM writes for products, variants, price tiers and image rows, and raises domain
errors that the router maps to machine ``{"code": …}`` responses (same shape as
``services/auth``). No pricing math (Rule 2) and no hardcoded prices/types (Rule 4) — every
value comes from the validated request; money stays integer minor units.

Uniqueness (product ``slug``, variant ``sku``) is guarded two ways: an explicit pre-check for a
clear error code, backed by a catch on the DB's ``IntegrityError`` so a race still fails safely
rather than 500-ing.

**Every write here invalidates the storefront's cache for what it touched** (§14, phase-7 T22) —
see :func:`_revalidate_product`. The hook lives in this service rather than in the router because
this is the layer that knows *what changed*: a renamed slug retires a URL, a re-categorised product
leaves a listing behind, and neither is visible from the response body.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.catalogue import (
    Category,
    PriceTier,
    Product,
    ProductImage,
    ProductVariant,
)
from app.schemas.admin_catalogue import (
    PriceTierIn,
    ProductCreate,
    ProductUpdate,
    VariantCreate,
    VariantUpdate,
)
from app.services.revalidation import (
    request_catalogue_revalidation,
    revalidation_enabled,
)


class AdminCatalogueError(Exception):
    """Base class for admin catalogue domain errors."""


class ProductNotFound(AdminCatalogueError):
    """No product with the given id."""


class SlugTaken(AdminCatalogueError):
    """Another product already uses the requested slug."""


class CategoryNotFound(AdminCatalogueError):
    """The referenced category id does not exist."""


class VariantNotFound(AdminCatalogueError):
    """No variant with the given id under this product."""


class SkuTaken(AdminCatalogueError):
    """Another variant already uses the requested SKU."""


class ImageNotFound(AdminCatalogueError):
    """No image with the given id under this product."""


class PriceTierInvalid(AdminCatalogueError):
    """The submitted price-tier ladder is not a coherent, non-overlapping set."""


_PRODUCT_LOADS = (
    selectinload(Product.images),
    selectinload(Product.variants),
    selectinload(Product.price_tiers),
)


async def _category_slug(db: AsyncSession, category_id: int) -> str | None:
    return await db.scalar(select(Category.slug).where(Category.id == category_id))


async def _revalidate_product(
    db: AsyncSession,
    product_id: int,
    *,
    also_products: Iterable[str] = (),
    also_categories: Iterable[str] = (),
) -> None:
    """Drop the storefront's cached pages for a product and the listing it sits in (§14).

    **Call after the commit, never before**: the web tier re-fetches as soon as it is told, and a
    pre-commit call makes it cache the row the write was about to replace — an invalidation that
    entrenches the stale page rather than clearing it.

    ``also_products`` / ``also_categories`` carry the slugs the row no longer has: a renamed
    product still has a cached page under its old slug, and a re-categorised one still appears in
    the listing it left.

    Off by default (``WEB_REVALIDATE_SECRET`` empty), and the gate is checked before the query so
    the common case costs nothing.
    """
    if not revalidation_enabled():
        return

    row = (
        await db.execute(
            select(Product.slug, Category.slug)
            .join(Category, Category.id == Product.category_id)
            .where(Product.id == product_id)
        )
    ).first()

    products = list(also_products)
    categories = list(also_categories)
    if row is not None:
        products.append(row[0])
        categories.append(row[1])

    await request_catalogue_revalidation(products=products, categories=categories)


# --- Products ---------------------------------------------------------------


async def list_products(db: AsyncSession) -> Sequence[Product]:
    """All products, active and inactive, ordered by id (admin view)."""
    result = await db.execute(select(Product).order_by(Product.id))
    return result.scalars().all()


async def get_product(db: AsyncSession, product_id: int) -> Product:
    """A single product with images, variants and tiers eager-loaded."""
    product = await db.scalar(
        select(Product).where(Product.id == product_id).options(*_PRODUCT_LOADS)
    )
    if product is None:
        raise ProductNotFound
    return product


async def _require_category(db: AsyncSession, category_id: int) -> None:
    exists = await db.scalar(select(Category.id).where(Category.id == category_id))
    if exists is None:
        raise CategoryNotFound


async def _slug_conflict(db: AsyncSession, slug: str, *, exclude_id: int | None = None) -> bool:
    stmt = select(Product.id).where(Product.slug == slug)
    if exclude_id is not None:
        stmt = stmt.where(Product.id != exclude_id)
    return await db.scalar(stmt) is not None


async def create_product(db: AsyncSession, data: ProductCreate) -> Product:
    await _require_category(db, data.category_id)
    if await _slug_conflict(db, data.slug):
        raise SlugTaken

    product = Product(**data.model_dump())
    db.add(product)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise SlugTaken from exc
    created = await get_product(db, product.id)
    await _revalidate_product(db, product.id)
    return created


async def update_product(db: AsyncSession, product_id: int, data: ProductUpdate) -> Product:
    product = await get_product(db, product_id)
    fields = data.model_dump(exclude_unset=True)

    if "category_id" in fields:
        await _require_category(db, fields["category_id"])
    if "slug" in fields and await _slug_conflict(db, fields["slug"], exclude_id=product_id):
        raise SlugTaken

    previous_slug = product.slug
    previous_category_id = product.category_id

    for key, value in fields.items():
        setattr(product, key, value)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise SlugTaken from exc

    updated = await get_product(db, product_id)
    retired_products = [previous_slug] if previous_slug != updated.slug else []
    retired_categories: list[str] = []
    if previous_category_id != updated.category_id:
        left_behind = await _category_slug(db, previous_category_id)
        if left_behind is not None:
            retired_categories.append(left_behind)
    await _revalidate_product(
        db,
        product_id,
        also_products=retired_products,
        also_categories=retired_categories,
    )
    return updated


async def deactivate_product(db: AsyncSession, product_id: int) -> Product:
    """Soft-delete: set ``is_active = False``. Catalogue rows are never hard-deleted (orders
    will snapshot them in Phase 2)."""
    product = await get_product(db, product_id)
    product.is_active = False
    await db.commit()
    deactivated = await get_product(db, product_id)
    # The public routes serve active products only, so this turns a live page into a 404. A cached
    # copy of the old page would keep selling it for the length of the backstop.
    await _revalidate_product(db, product_id)
    return deactivated


# --- Variants ---------------------------------------------------------------


async def _get_variant(db: AsyncSession, product_id: int, variant_id: int) -> ProductVariant:
    variant = await db.scalar(
        select(ProductVariant).where(
            ProductVariant.id == variant_id, ProductVariant.product_id == product_id
        )
    )
    if variant is None:
        raise VariantNotFound
    return variant


async def _sku_conflict(db: AsyncSession, sku: str, *, exclude_id: int | None = None) -> bool:
    stmt = select(ProductVariant.id).where(ProductVariant.sku == sku)
    if exclude_id is not None:
        stmt = stmt.where(ProductVariant.id != exclude_id)
    return await db.scalar(stmt) is not None


async def create_variant(db: AsyncSession, product_id: int, data: VariantCreate) -> ProductVariant:
    await get_product(db, product_id)  # 404 if the product is gone
    if await _sku_conflict(db, data.sku):
        raise SkuTaken

    variant = ProductVariant(product_id=product_id, **data.model_dump())
    db.add(variant)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise SkuTaken from exc
    await db.refresh(variant)
    await _revalidate_product(db, product_id)
    return variant


async def update_variant(
    db: AsyncSession, product_id: int, variant_id: int, data: VariantUpdate
) -> ProductVariant:
    variant = await _get_variant(db, product_id, variant_id)
    fields = data.model_dump(exclude_unset=True)
    if "sku" in fields and await _sku_conflict(db, fields["sku"], exclude_id=variant_id):
        raise SkuTaken

    for key, value in fields.items():
        setattr(variant, key, value)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise SkuTaken from exc
    await db.refresh(variant)
    await _revalidate_product(db, product_id)
    return variant


async def delete_variant(db: AsyncSession, product_id: int, variant_id: int) -> None:
    variant = await _get_variant(db, product_id, variant_id)
    await db.delete(variant)
    await db.commit()
    await _revalidate_product(db, product_id)


# --- Price tiers (replace-the-whole-set) ------------------------------------


def _validate_ladder(tiers: list[PriceTierIn]) -> list[PriceTierIn]:
    """Return the tiers sorted into a coherent, non-overlapping ladder, or raise.

    Data integrity only, not pricing (Rule 2): ``max_qty`` (when set) must be ``>= min_qty``;
    sorted by ``min_qty`` the ranges must not overlap; only the final tier may be open-ended
    (``max_qty is None``). Gaps between tiers are permitted.
    """
    for tier in tiers:
        if tier.max_qty is not None and tier.max_qty < tier.min_qty:
            raise PriceTierInvalid

    ordered = sorted(tiers, key=lambda t: t.min_qty)
    for i, tier in enumerate(ordered):
        is_last = i == len(ordered) - 1
        if tier.max_qty is None and not is_last:
            raise PriceTierInvalid  # open-ended tier must be the top tier
        if not is_last:
            nxt = ordered[i + 1]
            # tier.max_qty is guaranteed set here (open-ended only allowed last).
            if tier.max_qty is None or tier.max_qty >= nxt.min_qty:
                raise PriceTierInvalid  # overlapping (or duplicate) ranges
    return ordered


async def replace_price_tiers(
    db: AsyncSession, product_id: int, tiers: list[PriceTierIn]
) -> Sequence[PriceTier]:
    """Atomically replace all price-tier rows for a product with the validated ladder."""
    product = await get_product(db, product_id)
    ordered = _validate_ladder(tiers)

    for existing in list(product.price_tiers):
        await db.delete(existing)
    await db.flush()

    for tier in ordered:
        db.add(PriceTier(product_id=product_id, **tier.model_dump()))
    await db.commit()

    result = await db.execute(
        select(PriceTier)
        .where(PriceTier.product_id == product_id)
        .order_by(PriceTier.min_qty, PriceTier.id)
    )
    await _revalidate_product(db, product_id)
    return result.scalars().all()


# --- Images -----------------------------------------------------------------


async def create_image(
    db: AsyncSession,
    product_id: int,
    *,
    url: str,
    alt_ar: str | None,
    alt_en: str | None,
    sort_order: int,
) -> ProductImage:
    """Persist an image row pointing at an already-uploaded ``url`` (never base64, §13.3)."""
    await get_product(db, product_id)  # 404 if the product is gone
    image = ProductImage(
        product_id=product_id,
        url=url,
        alt_ar=alt_ar,
        alt_en=alt_en,
        sort_order=sort_order,
    )
    db.add(image)
    await db.commit()
    await db.refresh(image)
    await _revalidate_product(db, product_id)
    return image


async def get_image(db: AsyncSession, product_id: int, image_id: int) -> ProductImage:
    image = await db.scalar(
        select(ProductImage).where(
            ProductImage.id == image_id, ProductImage.product_id == product_id
        )
    )
    if image is None:
        raise ImageNotFound
    return image


async def delete_image(db: AsyncSession, product_id: int, image_id: int) -> str:
    """Delete the image row and return its ``url`` so the router can drop the stored object."""
    image = await get_image(db, product_id, image_id)
    url = image.url
    await db.delete(image)
    await db.commit()
    await _revalidate_product(db, product_id)
    return url
