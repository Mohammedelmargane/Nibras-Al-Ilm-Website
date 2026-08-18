"""Cart service — session-scoped cart building on the T3 pricing formula (SPEC §3, §4, §13).

Web-agnostic (no ``Request``/``HTTPException``); the router owns HTTP and maps these domain
errors to machine ``{"code": …}`` keys. Every mutation **re-validates** the line server-side —
the variant exists, its product is active and purchasable, and stock covers the quantity (Rule 3
precursor, §13.1) — and rejects with a specific error rather than silently correcting. Money is
never taken from the client: :func:`price_cart` re-derives every price through the single
``PricingService`` (Rule 2, §13.2) and persists ``unit_price``/``line_total`` onto each
``CartItem`` only as a display cache (checkout re-prices, T8).

A cart is owned by a registered ``user_id`` or a guest ``session_id`` (Q12). Phase 2 lines are
variant-based and reference ``standard`` products only (Q1/Q7).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.cart import Cart, CartItem
from app.models.catalogue import ProductType, ProductVariant
from app.models.commerce import Coupon
from app.schemas.cart import CartItemOut, CartOut
from app.schemas.catalogue import Locale
from app.schemas.pricing import CurrencyOut, QuoteLineRequest, QuoteRequest
from app.services import pricing
from app.services.catalogue import _pick


@dataclass(frozen=True)
class CartOwner:
    """Who a cart belongs to: a registered user **or** a guest session (never neither)."""

    user_id: uuid.UUID | None
    session_id: str | None


class CartError(Exception):
    """Base class for cart domain errors."""


class CartItemNotFound(CartError):
    """No line with the given id in this owner's cart."""


class VariantUnavailable(CartError):
    """The variant does not exist, or its product is inactive."""


class ItemNotPurchasable(CartError):
    """The variant's product cannot be bought in Phase 2 (not a ``standard`` product, Q7)."""


class InsufficientStock(CartError):
    """The requested quantity exceeds the variant's stock."""


class EmptyCart(CartError):
    """A coupon cannot be applied to a cart with no lines."""


async def get_or_create_cart(db: AsyncSession, owner: CartOwner) -> Cart:
    """Return the owner's cart (items → variant → product and coupon eager-loaded), creating one.

    Keyed by ``user_id`` for a registered user, else by the guest ``session_id`` (only guest carts
    have a null ``user_id``). A freshly created cart has no items.
    """
    # ``populate_existing`` so a reload after a mutation refreshes an already-identity-mapped
    # cart's eager collections (items/coupon) from the DB rather than keeping their stale loaded
    # state — by default a query does not overwrite attributes already loaded on an instance.
    stmt = (
        select(Cart)
        .options(
            selectinload(Cart.items)
            .selectinload(CartItem.variant)
            .selectinload(ProductVariant.product),
            selectinload(Cart.coupon),
        )
        .execution_options(populate_existing=True)
    )
    if owner.user_id is not None:
        stmt = stmt.where(Cart.user_id == owner.user_id)
    else:
        stmt = stmt.where(Cart.session_id == owner.session_id, Cart.user_id.is_(None))

    cart = await db.scalar(stmt)
    if cart is None:
        db.add(
            Cart(
                user_id=owner.user_id,
                session_id=None if owner.user_id is not None else owner.session_id,
            )
        )
        await db.flush()
        # Re-select so the returned instance has its (empty) collections eager-loaded — accessing
        # a freshly constructed object's relationships would otherwise lazy-load under async.
        cart = await db.scalar(stmt)
    return cart


async def _validate_variant(
    db: AsyncSession, variant_id: int, requested_qty: int
) -> ProductVariant:
    """Re-validate a line server-side (§13.1); raise a specific error, never silently correct."""
    variant = await db.scalar(
        select(ProductVariant)
        .where(ProductVariant.id == variant_id)
        .options(selectinload(ProductVariant.product))
    )
    if variant is None or not variant.product.is_active:
        raise VariantUnavailable(str(variant_id))
    if variant.product.type != ProductType.standard:
        raise ItemNotPurchasable(variant.product.type.value)
    if variant.stock_qty < requested_qty:
        raise InsufficientStock(str(variant_id))
    return variant


def _quote_request(cart: Cart, *, coupon_code: str | None) -> QuoteRequest:
    """Build a pricing request from the cart's variant lines (all variant-based in Phase 2)."""
    return QuoteRequest(
        lines=[
            QuoteLineRequest(variant_id=item.product_variant_id, quantity=item.quantity)
            for item in cart.items
        ],
        coupon_code=coupon_code,
    )


async def add_item(db: AsyncSession, owner: CartOwner, variant_id: int, quantity: int) -> Cart:
    """Add a variant line, merging into an existing line for the same variant.

    The **merged** quantity is validated against stock, so a shopper can't step past stock by
    adding the same variant repeatedly.
    """
    cart = await get_or_create_cart(db, owner)
    existing = next((item for item in cart.items if item.product_variant_id == variant_id), None)
    target_qty = (existing.quantity if existing else 0) + quantity
    await _validate_variant(db, variant_id, target_qty)

    if existing is not None:
        existing.quantity = target_qty
    else:
        db.add(CartItem(cart_id=cart.id, product_variant_id=variant_id, quantity=quantity))
    await db.flush()
    return await get_or_create_cart(db, owner)


async def update_item(
    db: AsyncSession, owner: CartOwner, item_id: uuid.UUID, quantity: int
) -> Cart:
    """Set a line's quantity outright; re-validate stock (§13.1)."""
    cart = await get_or_create_cart(db, owner)
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise CartItemNotFound(str(item_id))
    await _validate_variant(db, item.product_variant_id, quantity)
    item.quantity = quantity
    await db.flush()
    return await get_or_create_cart(db, owner)


async def remove_item(db: AsyncSession, owner: CartOwner, item_id: uuid.UUID) -> Cart:
    """Remove a line from the owner's cart."""
    cart = await get_or_create_cart(db, owner)
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise CartItemNotFound(str(item_id))
    await db.delete(item)
    await db.flush()
    return await get_or_create_cart(db, owner)


async def apply_coupon(db: AsyncSession, redis: Redis, owner: CartOwner, code: str) -> Cart:
    """Validate a coupon against the current cart (Rule 4) and store it; reject if inapplicable.

    Validation is the PricingService's job — a full re-price with the code raises the specific
    :class:`pricing.CouponError` (or a variant error) when it does not apply, and the coupon is
    **not** stored. On success the resolved ``Coupon.id`` is saved on the cart.
    """
    cart = await get_or_create_cart(db, owner)
    if not cart.items:
        raise EmptyCart()

    breakdown = await pricing.quote(
        db, redis, _quote_request(cart, coupon_code=code), use_cache=False
    )
    # quote validated the code and returned its normalised form; resolve the row to store its id.
    cart.coupon_id = await db.scalar(select(Coupon.id).where(Coupon.code == breakdown.coupon_code))
    await db.flush()
    return await get_or_create_cart(db, owner)


async def remove_coupon(db: AsyncSession, owner: CartOwner) -> Cart:
    """Clear any applied coupon."""
    cart = await get_or_create_cart(db, owner)
    cart.coupon_id = None
    await db.flush()
    return await get_or_create_cart(db, owner)


async def _empty_currency(db: AsyncSession) -> CurrencyOut:
    return CurrencyOut(
        code=await pricing._currency_code(db),
        minor_unit_scale=await pricing._minor_unit_scale(db),
    )


async def price_cart(db: AsyncSession, redis: Redis, cart: Cart, *, locale: Locale) -> CartOut:
    """Re-price the cart through the PricingService and build the display model (Rule 2, §4).

    Persists each line's ``unit_price``/``line_total`` as a display cache; the authoritative
    money is the freshly recomputed breakdown returned here. An empty cart short-circuits to
    zeroed totals (the quote endpoint requires at least one line).
    """
    if not cart.items:
        return CartOut(
            id=cart.id,
            items=[],
            subtotal=0,
            discount=0,
            coupon_code=None,
            tax=0,
            shipping=0,
            grand_total=0,
            currency=await _empty_currency(db),
        )

    coupon_code = cart.coupon.code if cart.coupon is not None else None
    breakdown = await pricing.quote(
        db, redis, _quote_request(cart, coupon_code=coupon_code), use_cache=False
    )
    priced_by_variant = {line.variant_id: line for line in breakdown.lines}

    items_out: list[CartItemOut] = []
    for item in sorted(cart.items, key=lambda i: (i.created_at, str(i.id))):
        line = priced_by_variant[item.product_variant_id]
        item.unit_price = line.unit_price
        item.line_total = line.line_total
        variant = item.variant
        product = variant.product
        items_out.append(
            CartItemOut(
                id=item.id,
                variant_id=variant.id,
                product_id=product.id,
                product_slug=product.slug,
                product_name=_pick(product.name_ar, product.name_en, locale),
                variant_sku=variant.sku,
                variant_attributes=variant.attributes,
                quantity=item.quantity,
                unit_price=line.unit_price,
                line_total=line.line_total,
                components=line.components,
            )
        )
    await db.flush()

    return CartOut(
        id=cart.id,
        items=items_out,
        subtotal=breakdown.subtotal,
        discount=breakdown.discount,
        coupon_code=breakdown.coupon_code,
        tax=breakdown.tax,
        shipping=breakdown.shipping,
        grand_total=breakdown.grand_total,
        currency=breakdown.currency,
    )
