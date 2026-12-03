"""Cart service — session-scoped cart building on the T3 pricing formula (SPEC §3, §4, §13).

Web-agnostic (no ``Request``/``HTTPException``); the router owns HTTP and maps these domain
errors to machine ``{"code": …}`` keys. Every mutation **re-validates** the line server-side —
the variant exists, its product is active and purchasable, and stock covers the quantity (Rule 3
precursor, §13.1) — and rejects with a specific error rather than silently correcting. Money is
never taken from the client: :func:`price_cart` re-derives every price through the single
``PricingService`` (Rule 2, §13.2) and persists ``unit_price``/``line_total`` onto each
``CartItem`` only as a display cache (checkout re-prices, T8).

A cart is owned by a registered ``user_id`` or a guest ``session_id`` (Q12). Phase 2 lines are
variant-based and referenced ``standard`` products only (Q1/Q7); Phase 3 added configured-design
lines, Phase 6 the **personalised** line — one class roster sold N times (§7 item 5) — and Phase-7
T5 the §9 **upload** line.

**An upload line is a variant line plus an artwork reference** (D3/D10), and the artwork is the
whole of what makes it different. :func:`_validate_upload_line` is the Rule-3 gate over it and runs
in exactly two places — cart-add, and again at checkout (§13.1) — re-deriving from the database
every time that the file exists, is this session's, is really a §9 artwork record, is not known
infected, and that every warning the server computes *now* was one the customer accepted. It is
deliberately **not** run on a plain cart read: the two gates §13.1 names are the two that matter,
and refusing a cart *read* because the shop recalibrated ``upload.warn_dpi`` would hand a customer
a cart they cannot empty, price or fix.

**A personalised line's quantity is not a number the cart stores an opinion about.** It *is* the
roster's row count (phase-6 Q5), re-derived by :func:`sync_personalization_quantities` at the top of
every price, because the count moves after the line is added — a classmate submits through the class
link, the representative corrects the table. ``update_item`` refuses to set it at all. The stored
column is a cache of that derivation, the same posture ``unit_price`` already takes towards the
price (Rule 2).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.asset import UploadedAsset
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
from app.services import personalization, preflight, pricing, virusscan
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
    """The variant's product is not one a variant line may buy (``pricing.PURCHASABLE_TYPES``)."""


class ArtworkUnavailable(CartError):
    """The artwork does not exist, or is not owned by this cart's owner (Phase-7 T5)."""


class ArtworkUnreadable(CartError):
    """The asset carries no §9 artwork preflight record, so nothing can vouch for the file.

    Raised for a §5.7 configurator image referenced as print artwork, and for a record too damaged
    to read. Refused rather than passed: an asset whose preflight cannot be read must never be
    reported as clean (the mirror of ``assets.report_for`` refusing an artwork record).
    """


class ArtworkRequired(CartError):
    """An §9 upload line was added without artwork — the one thing that line *is* (D3)."""


class ArtworkNotAllowed(CartError):
    """Artwork was attached to a line that does not print a supplied file."""


class WarningsNotAcknowledged(CartError):
    """§9 warnings the server computed were not among the ones the customer accepted.

    §9's results are warnings, not blocks — a print customer may want their unconventional file
    printed anyway. What is enforced is that they were *told*: the order proceeds once each
    computed warning is acknowledged, and never before.
    """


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
            # Upload lines (Phase-7 T5): the filename and the §9 findings the cart displays.
            selectinload(Cart.items).selectinload(CartItem.uploaded_asset),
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


# Product types whose ``stock_qty`` counts things on a shelf, and so gates a line's quantity.
#
# An §9 upload order is a print **service**: its variant names a *size*, not an item held in stock,
# nothing decrements it (``services/inventory`` moves stock only for design lines), and its tier
# ladder has an open-ended `20+` band — so measuring a made-to-order run against the seeded nominal
# 999 would refuse a large order with "insufficient stock", which is the wrong reason for a limit
# the shop never set. Written as an **exemption** rather than an allow-list on purpose: a product
# type added later is stock-checked until someone says otherwise, which is the safe direction to
# fail. (Decided with the product owner 2026-09-05, during T5.)
STOCK_EXEMPT_TYPES = frozenset({ProductType.upload.value})


async def _validate_variant(
    db: AsyncSession, variant_id: int, requested_qty: int
) -> ProductVariant:
    """Re-validate a line server-side (§13.1); raise a specific error, never silently correct.

    The stock check applies to the types that actually hold stock (:data:`STOCK_EXEMPT_TYPES`).
    """
    variant = await db.scalar(
        select(ProductVariant)
        .where(ProductVariant.id == variant_id)
        .options(selectinload(ProductVariant.product))
    )
    if variant is None or not variant.product.is_active:
        raise VariantUnavailable(str(variant_id))
    # One list, read from the module that prices these lines, so the cart and the quote can never
    # disagree about what is buyable (T5 admitted `upload` there, D3).
    if variant.product.type.value not in pricing.PURCHASABLE_TYPES:
        raise ItemNotPurchasable(variant.product.type.value)
    if variant.product.type.value not in STOCK_EXEMPT_TYPES and variant.stock_qty < requested_qty:
        raise InsufficientStock(str(variant_id))
    return variant


@dataclass(frozen=True)
class ValidatedArtwork:
    """The outcome of the §9 gate: the resolved file and the findings computed *just now*.

    ``warnings`` is what the customer is being held to — the codes at ``warn`` severity — and
    ``findings`` is the whole set, ``ok`` and ``not_checked`` included, because a report that
    omitted what it could not inspect would read as a clean bill of health (D11).
    """

    asset: UploadedAsset
    findings: tuple[preflight.PreflightFinding, ...]
    ordered: tuple[float, float] | None

    @property
    def warnings(self) -> tuple[str, ...]:
        return tuple(f.code for f in self.findings if f.severity == preflight.SEVERITY_WARN)


async def _validate_upload_line(
    db: AsyncSession,
    owner: CartOwner,
    variant: ProductVariant,
    asset_id: uuid.UUID | None,
    acknowledged: Sequence[str],
) -> ValidatedArtwork | None:
    """The §9 Rule-3 gate over one line's artwork; ``None`` when the line carries none.

    Run at cart-add and again at checkout (§13.1) — never on a cart read (see the module
    docstring). Nothing is taken from the request but the two ids and the acknowledgement list:
    every finding is recomputed from the stored file profile against the size actually ordered and
    the thresholds in force *now* (Rule 4, D12).

    The refusals, each with its own code (§13.1 — reject, never silently correct):

    * the variant prints a supplied file and none was named → :class:`ArtworkRequired`;
    * artwork was named for a variant that prints no supplied file → :class:`ArtworkNotAllowed`;
    * the asset is missing **or another owner's** → :class:`ArtworkUnavailable`, the same generic
      answer a foreign design gets, so a cart cannot enumerate other people's uploads;
    * it carries no §9 artwork record → :class:`ArtworkUnreadable`;
    * a scanner has already found it infected → ``virusscan.AssetInfected``. A **pending** scan does
      not refuse: §9 gates staff access, not checkout (D14).
    * a computed warning is not among the acknowledged codes → :class:`WarningsNotAcknowledged`.

    On success the acknowledgement is recorded on the asset (D10) — the **server's** computed
    warning set, never the client's list, because what §9 asks to be recorded is what the customer
    accepted, and only the server knows what that was.
    """
    is_upload = variant.product.type is ProductType.upload
    if asset_id is None:
        if is_upload:
            raise ArtworkRequired(str(variant.id))
        return None
    if not is_upload:
        raise ArtworkNotAllowed(str(variant.id))

    try:
        asset = await asset_service.get_asset(db, _asset_owner_of(owner), asset_id)
    except asset_service.AssetNotFound as exc:
        raise ArtworkUnavailable(str(asset_id)) from exc

    virusscan.assert_not_infected([asset])

    ordered = preflight.ordered_size(variant)
    try:
        findings = await preflight.findings_for(db, asset, ordered=ordered)
    except preflight.CorruptArtwork as exc:
        raise ArtworkUnreadable(str(asset_id)) from exc

    validated = ValidatedArtwork(asset=asset, findings=findings, ordered=ordered)
    unacknowledged = [code for code in validated.warnings if code not in set(acknowledged)]
    if unacknowledged:
        raise WarningsNotAcknowledged(", ".join(unacknowledged))

    asset.acknowledged_warnings = list(validated.warnings)
    asset.acknowledged_at = datetime.now(UTC)
    return validated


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


def _asset_owner_of(owner: CartOwner) -> asset_service.AssetOwner:
    """The cart owner as an asset owner — the sibling of :func:`_design_owner_of`.

    Distinct from :func:`asset_owner_of`, which reads the same pair off a **cart row** for the
    re-price path; this one is for the mutation path, which holds the owner before any row.
    """
    return asset_service.AssetOwner(user_id=owner.user_id, session_id=owner.session_id)


def asset_owner_of(cart: Cart) -> asset_service.AssetOwner:
    """The §5.7 image-asset owner a cart's design lines are re-validated against (Phase-5 T10).

    Read off the **cart row** rather than passed in, because the two callers that re-price a cart
    (``price_cart`` and checkout) are reached from places that hold the owner in different shapes,
    and the row is the one place both agree on. A cart and the assets its designs reference belong
    to the same customer by construction — the cart is created for that session or user.
    """
    return asset_service.AssetOwner(user_id=cart.user_id, session_id=cart.session_id)


def _quote_request(cart: Cart, *, coupon_code: str | None) -> QuoteRequest:
    """Build a pricing request from the cart's lines (variant and/or configured-design).

    Both order-level modifiers come off the cart row: the coupon the caller resolved, and §4's rush
    flag. ``rush`` is read here rather than passed in because there is only one answer to it — the
    one persisted on the cart — and a caller that could supply a different one is a caller that
    could price an order the customer never saw (Rule 2).
    """
    return QuoteRequest(
        lines=[_quote_line(item) for item in _sorted_items(cart)],
        coupon_code=coupon_code,
        rush=cart.is_rush,
    )


async def add_item(
    db: AsyncSession,
    owner: CartOwner,
    variant_id: int,
    quantity: int,
    *,
    uploaded_asset_id: uuid.UUID | None = None,
    acknowledged_warnings: Sequence[str] = (),
) -> Cart:
    """Add a variant line — standard, or §9 upload when it names artwork (D3).

    The **merged** quantity is validated against stock, so a shopper can't step past stock by
    adding the same variant repeatedly.

    Merging is on the pair **(variant, artwork)**. Two different files ordered at A4 are two lines,
    not one at quantity two: they are two different print jobs that happen to share a size. A
    standard line carries ``None`` on the artwork side, so its merge behaviour is exactly what it
    always was.
    """
    cart = await get_or_create_cart(db, owner)
    existing = next(
        (
            item
            for item in cart.items
            if item.product_variant_id == variant_id and item.uploaded_asset_id == uploaded_asset_id
        ),
        None,
    )
    target_qty = (existing.quantity if existing else 0) + quantity
    variant = await _validate_variant(db, variant_id, target_qty)
    await _validate_upload_line(db, owner, variant, uploaded_asset_id, acknowledged_warnings)

    if existing is not None:
        existing.quantity = target_qty
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                product_variant_id=variant_id,
                uploaded_asset_id=uploaded_asset_id,
                quantity=quantity,
            )
        )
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


async def set_rush(db: AsyncSession, owner: CartOwner, rush: bool) -> Cart:
    """Set or clear §4's rush-turnaround request on the owner's cart.

    Unlike :func:`apply_coupon` there is nothing to validate: a coupon can fail to apply, a request
    for rush cannot. What it *costs* is the ``pricing.rush_fee`` Setting, read on the next re-price
    like every other rate (Rule 2/4) — so a shop that does not sell rush has no row, and the flag
    simply adds nothing rather than being refused here on a policy this module does not hold.
    """
    cart = await get_or_create_cart(db, owner)
    cart.is_rush = rush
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
            is_rush=cart.is_rush,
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
                    line_components=line.line_components,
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
        artwork = item.uploaded_asset
        items_out.append(
            CartItemOut(
                id=item.id,
                # "standard" or, for an §9 upload line, "upload" — the product's own type, taken
                # from the priced line rather than inferred from the artwork being present.
                item_type=line.item_type,
                product_name=_pick(product.name_ar, product.name_en, locale),
                quantity=item.quantity,
                unit_price=line.unit_price,
                line_total=line.line_total,
                components=line.components,
                line_components=line.line_components,
                variant_id=variant.id,
                product_id=product.id,
                product_slug=product.slug,
                variant_sku=variant.sku,
                variant_attributes=variant.attributes,
                uploaded_asset_id=item.uploaded_asset_id,
                artwork_filename=artwork.original_filename if artwork is not None else None,
                # Read off the stored record rather than recomputed: this is a **display** path,
                # and the enforcing copy runs at add and at checkout (module docstring). Fetching
                # thresholds per line on every cart render would also put six checks × N lines on
                # the read path for a number nothing decides on.
                artwork_acknowledged=(
                    list(artwork.acknowledged_warnings or ())
                    if artwork is not None and artwork.acknowledged_warnings is not None
                    else None
                ),
            )
        )
    await db.flush()

    return CartOut(
        id=cart.id,
        items=items_out,
        subtotal=breakdown.subtotal,
        discount=breakdown.discount,
        coupon_code=breakdown.coupon_code,
        is_rush=cart.is_rush,
        tax=breakdown.tax,
        shipping=breakdown.shipping,
        grand_total=breakdown.grand_total,
        currency=breakdown.currency,
    )
