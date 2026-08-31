"""Cart service — session-scoped cart building on the T3 pricing formula (SPEC §3, §4, §13).

Web-agnostic (no ``Request``/``HTTPException``); the router owns HTTP and maps these domain
errors to machine ``{"code": …}`` keys. Every mutation **re-validates** the line server-side —
the variant exists, its product is active and purchasable, and stock covers the quantity (Rule 3
precursor, §13.1) — and rejects with a specific error rather than silently correcting. Money is
never taken from the client: :func:`price_cart` re-derives every price through the single
``PricingService`` (Rule 2, §13.2) and persists ``unit_price``/``line_total`` onto each
``CartItem`` only as a display cache (checkout re-prices, T8).

A cart is owned by a registered ``user_id`` or a guest ``session_id`` (Q12). Phase 2 lines are
variant-based and reference ``standard`` products only (Q1/Q7); Phase 3 added configured-design
lines and Phase 6 the **personalised** line — one class roster sold N times (§7 item 5).

**A personalised line's quantity is not a number the cart stores an opinion about.** It *is* the
roster's row count (phase-6 Q5), re-derived by :func:`sync_personalization_quantities` at the top of
every price, because the count moves after the line is added — a classmate submits through the class
link, the representative corrects the table. ``update_item`` refuses to set it at all. The stored
column is a cache of that derivation, the same posture ``unit_price`` already takes towards the
price (Rule 2).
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
from app.models.design import Design
from app.schemas.cart import CartItemOut, CartOut
from app.schemas.catalogue import Locale
from app.schemas.pricing import (
    CurrencyOut,
    QuoteDesignLineRequest,
    QuoteLineRequest,
    QuoteRequest,
)
from app.services import assets as asset_service
from app.services import personalization, pricing
from app.services.catalogue import _pick
from app.services.design import DesignOwner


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


class DesignUnavailable(CartError):
    """The design does not exist, or is not owned by this cart's owner (Phase 3)."""


class EmptyCart(CartError):
    """A coupon cannot be applied to a cart with no lines."""


class QuantityDerived(CartError):
    """A personalised line's quantity is the roster's row count and cannot be set (phase-6 Q5).

    Refused rather than accepted-and-overwritten: sixty names at quantity 2 is either 120 stoles or
    a bug, and there is no way to tell which from the request (§13.1). The way to change it is to
    change the roster.
    """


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
            # Design lines (Phase 3): the stole resolves the display name + is the pricing input.
            selectinload(Cart.items).selectinload(CartItem.design).selectinload(Design.stole_base),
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


def _sorted_items(cart: Cart) -> list[CartItem]:
    """Cart lines in a stable display order (creation time, id tiebreak).

    The pricing request is built in this order and :func:`pricing.quote` preserves line order, so
    the priced breakdown zips back to these items by position — robust for both variant and design
    lines (design lines can't be keyed by ``variant_id``).
    """
    return sorted(cart.items, key=lambda i: (i.created_at, str(i.id)))


def _quote_line(item: CartItem) -> QuoteLineRequest | QuoteDesignLineRequest:
    """The pricing request for one cart line — a variant line or a configured-design line."""
    if item.design_id is not None:
        design = item.design
        return QuoteDesignLineRequest(
            stole_base_id=design.stole_base_id,
            method=design.method,
            canvas_json=design.canvas_json,
            quantity=item.quantity,
            # Naming the roster is what applies §4's per-unit `personalization_fee` (T6). The fee's
            # amount and the set's ownership are re-resolved inside the PricingService; nothing
            # about the money crosses this boundary (Rule 2).
            personalization_set_id=item.personalization_set_id,
        )
    return QuoteLineRequest(variant_id=item.product_variant_id, quantity=item.quantity)


def asset_owner_of(cart: Cart) -> asset_service.AssetOwner:
    """The §5.7 image-asset owner a cart's design lines are re-validated against (Phase-5 T10).

    Read off the **cart row** rather than passed in, because the two callers that re-price a cart
    (``price_cart`` and checkout) are reached from places that hold the owner in different shapes,
    and the row is the one place both agree on. A cart and the assets its designs reference belong
    to the same customer by construction — the cart is created for that session or user.
    """
    return asset_service.AssetOwner(user_id=cart.user_id, session_id=cart.session_id)


def _quote_request(cart: Cart, *, coupon_code: str | None) -> QuoteRequest:
    """Build a pricing request from the cart's lines (variant and/or configured-design)."""
    return QuoteRequest(
        lines=[_quote_line(item) for item in _sorted_items(cart)],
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


async def _design_for_owner(db: AsyncSession, owner: CartOwner, design_id: uuid.UUID) -> Design:
    """Load a design this cart's owner may add, or raise :class:`DesignUnavailable`.

    A guest can only add a design owned by its own session; a registered user only their own. A
    design owned by someone else is indistinguishable from a missing one (anti-enumeration).
    """
    design = await db.get(Design, design_id)
    if design is None:
        raise DesignUnavailable(str(design_id))
    if owner.user_id is not None:
        owns = design.user_id == owner.user_id
    else:
        owns = design.user_id is None and design.session_id == owner.session_id
    if not owns:
        raise DesignUnavailable(str(design_id))
    return design


async def add_design_item(
    db: AsyncSession, owner: CartOwner, design_id: uuid.UUID, quantity: int
) -> Cart:
    """Add a configured-design line, merging into an existing line for the same design (Phase 3).

    The design must be owned by this cart's owner. It is **not** re-validated here — the single
    Rule-3 gate is :func:`price_cart`, which re-prices every line through the T5 design validator
    (§13.1); an invalid design raises there and the request rolls back with nothing persisted.

    **A personalised line is never merged into**, even though it carries this same ``design_id`` as
    its master (Phase-6 T7). A design with marked fields is still an ordinary design and may be
    bought on its own, printing the placeholder as drawn (phase-6 Q19) — so buying one stole of the
    master while a roster of sixty sits in the cart is two lines, not a roster of sixty-one.
    """
    cart = await get_or_create_cart(db, owner)
    await _design_for_owner(db, owner, design_id)
    existing = next(
        (
            item
            for item in cart.items
            if item.design_id == design_id and item.personalization_set_id is None
        ),
        None,
    )
    if existing is not None:
        existing.quantity += quantity
    else:
        db.add(CartItem(cart_id=cart.id, design_id=design_id, quantity=quantity))
    await db.flush()
    return await get_or_create_cart(db, owner)


def _design_owner_of(owner: CartOwner) -> DesignOwner:
    """The cart owner as a design/roster owner.

    The two dataclasses are structurally identical siblings rather than one shared type (the same
    relationship ``AssetOwner`` has with both), so the pair is restated at the boundary — which is
    what ``services.pricing`` and ``services.personalization`` already do in the other direction.
    """
    return DesignOwner(user_id=owner.user_id, session_id=owner.session_id)


async def add_personalization_item(db: AsyncSession, owner: CartOwner, set_id: uuid.UUID) -> Cart:
    """Add the class roster as **one** line, sold once per graduate (§7 item 5, Phase-6 T7).

    The request names the set and nothing else. The master is read off the roster rather than sent,
    and the quantity is its row count rather than a number the client picked (phase-6 Q5) — the two
    things §7 item 5 makes the server's, not the payload's.

    The set is resolved through :func:`app.services.personalization.get_set` under this cart's
    owner, so another session's roster answers the same generic 404 a missing one does — the
    anti-enumeration boundary designs, assets and quotes already hold. An **empty** roster is
    refused (:class:`~app.services.personalization.SetEmpty`): its line would have to be quantity
    zero, which is neither a purchase nor something ``cart_item``'s CHECK can hold.

    Adding the same roster twice **does not** double it. §7 item 5 says a single line item, and a
    roster is not a thing you can own two of — the second add re-derives the same count onto the
    same line, which is what a customer clicking twice means.

    Like :func:`add_design_item`, the master is not re-validated here: the Rule-3 gate is
    :func:`price_cart`, which re-prices the line through the T5 design validator, and the *rows* are
    re-measured at checkout where they become designs (§13.1, phase-6 Q6).
    """
    cart = await get_or_create_cart(db, owner)
    personalization_set, _ = await personalization.get_set(db, _design_owner_of(owner), set_id)
    rows = await personalization.row_count(db, set_id)
    if rows == 0:
        raise personalization.SetEmpty(set_id)

    existing = next((item for item in cart.items if item.personalization_set_id == set_id), None)
    if existing is not None:
        existing.quantity = rows
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                design_id=personalization_set.master_design_id,
                personalization_set_id=personalization_set.id,
                quantity=rows,
            )
        )
    await db.flush()
    return await get_or_create_cart(db, owner)


async def sync_personalization_quantities(db: AsyncSession, cart: Cart) -> None:
    """Re-derive every personalised line's quantity from its roster's live row count (phase-6 Q5).

    The count moves *after* the line is added — a classmate submits through the class link, the
    representative fixes three names that overflowed — and the stored column is only a cache of the
    derivation, exactly as ``unit_price`` is a cache of the price. Run at the top of the two places
    that build a pricing request (:func:`price_cart` and ``services.checkout.place_order``), so the
    quote, the stock check and the frozen order all see one number.

    A roster emptied out from under its line cannot happen: ``replace_rows`` refuses to empty a set
    a cart references (:class:`~app.services.personalization.SetInCart`), which is what keeps this
    from ever having to invent a meaning for quantity zero.
    """
    for item in cart.items:
        if item.personalization_set_id is None:
            continue
        rows = await personalization.row_count(db, item.personalization_set_id)
        if rows and rows != item.quantity:
            item.quantity = rows


async def update_item(
    db: AsyncSession, owner: CartOwner, item_id: uuid.UUID, quantity: int
) -> Cart:
    """Set a line's quantity outright; re-validate stock (§13.1).

    A **personalised** line refuses it (:class:`QuantityDerived`, phase-6 Q5): its quantity is the
    roster's row count, and the way to change it is to change the roster. The stock re-check applies
    to variant lines only — a design line carries no variant to check, and its stole's stock is
    covered by the validator on the re-price.
    """
    cart = await get_or_create_cart(db, owner)
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise CartItemNotFound(str(item_id))
    if item.personalization_set_id is not None:
        raise QuantityDerived(str(item_id))
    if item.product_variant_id is not None:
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
        db,
        redis,
        _quote_request(cart, coupon_code=code),
        use_cache=False,
        asset_owner=asset_owner_of(cart),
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

    A personalised line's **quantity** is re-derived first (phase-6 Q5), because it is as much a
    server-computed cache as its price is and the roster it counts can have changed since the line
    was added.
    """
    await sync_personalization_quantities(db, cart)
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
    items = _sorted_items(cart)
    breakdown = await pricing.quote(
        db,
        redis,
        _quote_request(cart, coupon_code=coupon_code),
        use_cache=False,
        asset_owner=asset_owner_of(cart),
    )
    # quote() preserves line order, so the priced lines align with ``items`` by position.
    items_out: list[CartItemOut] = []
    for item, line in zip(items, breakdown.lines, strict=True):
        item.unit_price = line.unit_price
        item.line_total = line.line_total
        if item.design_id is not None:
            design = item.design
            stole = design.stole_base
            items_out.append(
                CartItemOut(
                    id=item.id,
                    # A personalised line is a design line plus its roster (§7 item 5): every
                    # master field still describes the stole being printed, so only the type and
                    # the set id differ, and the cart renders "N names" off the derived quantity.
                    item_type=("design" if item.personalization_set_id is None else "personalized"),
                    product_name=_pick(stole.name_ar, stole.name_en, locale),
                    quantity=item.quantity,
                    unit_price=line.unit_price,
                    line_total=line.line_total,
                    components=line.components,
                    design_id=design.id,
                    stole_base_id=design.stole_base_id,
                    method=design.method.value,
                    thumbnail_url=design.thumbnail_url,
                    personalization_set_id=item.personalization_set_id,
                )
            )
            continue
        variant = item.variant
        product = variant.product
        items_out.append(
            CartItemOut(
                id=item.id,
                product_name=_pick(product.name_ar, product.name_en, locale),
                quantity=item.quantity,
                unit_price=line.unit_price,
                line_total=line.line_total,
                components=line.components,
                variant_id=variant.id,
                product_id=product.id,
                product_slug=product.slug,
                variant_sku=variant.sku,
                variant_attributes=variant.attributes,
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
