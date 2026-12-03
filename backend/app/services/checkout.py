"""Checkout service — freeze a cart into an order (SPEC §3, §4, §8, §10, §13).

The Phase-2 keystone and the sharpest expression of **Rule 2**: every line is re-priced from
scratch through the single ``PricingService`` (``use_cache=False``), and if the recomputed total
differs from the client's displayed one we raise :class:`PriceChanged` → the router returns ``409``
with the fresh breakdown so the customer re-confirms (§4). Nothing here invents pricing, shipping or
payment logic — it orchestrates the existing services:

* ``services.cart`` — load + re-validate the session cart (stock/active/purchasable, §13.1).
* ``services.pricing`` — the itemised money (Rule 2).
* ``services.shipping`` — resolve the zone, cost the chosen rate, resolve COD terms (Rule 4).
* ``services.payments`` — initiate payment behind the provider interface (§10).
* ``services.notifications`` — the bilingual confirmation (§10/§12).

The order is a set of **frozen snapshots** (§3): ``OrderItem`` carries the product/variant details
and the itemised ``price_breakdown`` so the order never dereferences live catalogue rows. Phase-7 T5
extends that to §9's **upload** line: the artwork, the preflight the server computed, the findings
at the size actually ordered and the customer's acknowledgement are frozen into
``OrderItem.artwork_snapshot`` (D10), because the asset row can be re-preflighted or judged against
a recalibrated threshold afterwards — and "what do the warnings say now" is a different question
from the one an order dispute asks. Phase 6 extends it to a **class roster** (§7 items 4/5): inside
this same transaction every row is re-measured, one ``Design`` is materialised per graduate
(phase-6 Q6) and all N substituted canvases are frozen into ``OrderItem.design_json`` — so editing
the master afterwards changes nothing about the placed order, and the class link stops accepting
names. The initial ``draft → awaiting_payment`` transition writes an ``OrderEvent`` (§8). The order
number is allocated race-free from a per-year counter (Q8). Web-agnostic — the router owns HTTP,
maps these domain errors to ``{"code": …}`` and commits once.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.commerce import ShippingRate, ShippingZone
from app.models.design import Design
from app.models.order import (
    Order,
    OrderEvent,
    OrderItem,
    OrderNumberCounter,
    OrderStatus,
    PaymentMethod,
)
from app.models.payment import Payment
from app.models.personalization import PersonalizationSet
from app.schemas.checkout import CheckoutAddress, CheckoutRequest, CheckoutResponse
from app.schemas.pricing import PriceBreakdown
from app.services import cart as cart_service
from app.services import personalization, pricing, shipping, stole_layout
from app.services.catalogue import _pick
from app.services.notifications import NotificationChannelKind, enqueue_notification
from app.services.payments import PaymentContext, get_payment_provider

ORDER_NUMBER_PREFIX = "NB"

# The confirmation template resolved bilingually by the order's language (§10/§12, Q4).
_CONFIRMATION_TEMPLATE = "order_confirmation"


class CheckoutError(Exception):
    """Base class for checkout domain errors."""


class InvalidShippingRate(CheckoutError):
    """The selected shipping rate is not an active rate of the resolved zone."""


class AddressRequired(CheckoutError):
    """A delivery rate was chosen without an address to resolve its zone from or deliver to."""


class PaymentMethodMismatch(CheckoutError):
    """The payment method belongs to the other fulfilment (§10).

    Cash on pickup is paid at the counter, so it needs an order that is collected; cash on delivery
    is paid at the door, so it needs one that is delivered.
    """


class PriceChanged(CheckoutError):
    """The re-priced total differs from the client's (§4): carry the fresh breakdown for the 409."""

    def __init__(self, breakdown: PriceBreakdown, grand_total: int) -> None:
        super().__init__("checkout.price_changed")
        self.breakdown = breakdown
        self.grand_total = grand_total


async def _next_order_number(db: AsyncSession) -> str:
    """Allocate the next ``NB-YYYY-NNNN`` number race-free from the per-year counter (Q8).

    A single atomic upsert-increment: the first order of the year inserts ``next_value = 1``; every
    later one increments the existing row under its lock, so concurrent checkouts serialise instead
    of racing a ``COUNT(*)+1``.
    """
    year = datetime.now(UTC).year
    stmt = (
        pg_insert(OrderNumberCounter)
        .values(year=year, next_value=1)
        .on_conflict_do_update(
            index_elements=[OrderNumberCounter.year],
            set_={"next_value": OrderNumberCounter.next_value + 1},
        )
        .returning(OrderNumberCounter.next_value)
    )
    seq = await db.scalar(stmt)
    return f"{ORDER_NUMBER_PREFIX}-{year}-{seq:04d}"


def _address_snapshot(address: CheckoutAddress) -> dict[str, str]:
    """Freeze the delivery address (§3 — the order never dereferences the live address table)."""
    return address.model_dump(exclude_none=True)


def _select_rate(rates: list[ShippingRate], rate_id: int) -> ShippingRate:
    rate = next((r for r in rates if r.id == rate_id and r.is_active), None)
    if rate is None:
        raise InvalidShippingRate(str(rate_id))
    return rate


async def _resolve_fulfilment(
    db: AsyncSession, request: CheckoutRequest
) -> tuple[ShippingRate, ShippingZone | None]:
    """The chosen rate, and the delivery zone it was resolved through (``None`` for pickup).

    In-store pickup is found by its rate alone: it is collected at the counter, so there is no
    address to ask for and no zone to price. A delivery resolves its zone from the address, and the
    rate must be one of that zone's. Either way the payment method must suit the fulfilment — an
    order accepted as "cash on pickup" but delivered would leave nobody placed to take the money.
    """
    pickup = await shipping.pickup_rate(db, request.shipping_rate_id)
    if pickup is not None:
        if request.payment_method == PaymentMethod.cash_on_delivery:
            raise PaymentMethodMismatch(request.payment_method.value)
        return pickup, None

    if request.shipping_address is None:
        # Not an active pickup, and nothing to resolve a delivery zone from. A pickup rate the shop
        # retired after the options were shown is a stale choice; any other rate is a delivery asked
        # for without an address — two different things to tell the customer.
        chosen = await db.get(ShippingRate, request.shipping_rate_id)
        if chosen is None or shipping.is_pickup(chosen):
            raise InvalidShippingRate(str(request.shipping_rate_id))
        raise AddressRequired(str(request.shipping_rate_id))
    if request.payment_method == PaymentMethod.cash_on_pickup:
        raise PaymentMethodMismatch(request.payment_method.value)
    zone = await shipping.resolve_zone(
        db, city=request.shipping_address.city, region=request.shipping_address.region
    )
    return _select_rate(list(zone.rates), request.shipping_rate_id), zone


def _freeze_personalization(
    set_id: uuid.UUID,
    master: Design,
    units: list[personalization.DerivedUnit],
) -> dict:
    """The class roster as the order will always see it: N canvases, frozen (§3, §7 item 4).

    Self-contained for the same reason the panel geometry beside it is
    (``stole_layout.freeze_style``, Phase-4 T10): production must never dereference a live row. The
    roster can be edited, a graduate's name corrected, the master redrawn — and none of it may move
    ink on an order already placed (Rule 3). So each unit carries its own substituted
    ``canvas_json``, at the size the verdict solved for it (phase-6 Q10), rather than a pointer to
    the ``Design`` row it was written to; ``design_id`` and ``entry_id`` ride along as provenance,
    not as things to read back.

    ``unit_index`` is 1-based — §7 item 6's ``order/NB-2026-0417/{index}_{name}/`` folder index,
    which T8 zero-pads to the row count's width (phase-6 Q14) and names from ``field_values``.
    """
    return {
        "set_id": str(set_id),
        "fields": personalization.fields_in(master.canvas_json),
        "units": [
            {
                "unit_index": unit.unit_index,
                "design_id": str(unit.design.id),
                "entry_id": str(unit.entry.id),
                "field_values": dict(unit.entry.field_values),
                "canvas_json": unit.canvas_json,
            }
            for unit in units
        ],
    }


def _freeze_artwork(validated: cart_service.ValidatedArtwork) -> dict:
    """The §9 artwork as the order will always see it (§3, §9, D10).

    Self-contained for the same reason the panel geometry and the roster beside it are: an order
    must never dereference a live row. The asset can be re-preflighted, re-uploaded, quarantined or
    judged against a threshold the shop recalibrates next month, and none of it may change what this
    order records the customer as having sent and accepted (Rule 3).

    The **URL and the storage key** ride along so the shop can still fetch the file the order was
    placed against; the bytes never do (§13.3). ``findings`` is the full set — ``ok`` and
    ``not_checked`` included — because a record that kept only the warnings would read as a clean
    bill of health for everything it could not inspect (D11).
    """
    asset = validated.asset
    return {
        "asset_id": str(asset.id),
        "original_filename": asset.original_filename,
        "stored_url": asset.stored_url,
        "storage_key": asset.storage_key,
        "mime": asset.mime,
        "size_bytes": asset.size_bytes,
        # The §9 record written at upload: the file's profile and its stored preview.
        "preflight": asset.preflight_result,
        # …and the verdicts, recomputed moments ago at the size this order actually bought.
        "ordered_size": (
            {"width_mm": validated.ordered[0], "height_mm": validated.ordered[1]}
            if validated.ordered is not None
            else None
        ),
        "findings": [finding.as_dict() for finding in validated.findings],
        "acknowledgement": {
            "codes": list(validated.warnings),
            "at": asset.acknowledged_at.isoformat() if asset.acknowledged_at else None,
        },
    }


async def place_order(
    db: AsyncSession,
    redis: Redis,
    owner: cart_service.CartOwner,
    request: CheckoutRequest,
) -> CheckoutResponse:
    """Re-price the cart, freeze it into an order, initiate payment and confirm (§3/§4/§8/§10).

    Raises the checkout/cart/pricing/shipping/payment domain errors; the router maps them to codes.
    """
    cart = await cart_service.get_or_create_cart(db, owner)
    if not cart.items:
        raise cart_service.EmptyCart()

    # A personalised line's quantity is its roster's row count (phase-6 Q5), and the roster can have
    # grown or shrunk since the line was added. Derived first so the stock check, the quote, the
    # frozen snapshot and the §10 inventory decrement all see the same number.
    await cart_service.sync_personalization_quantities(db, cart)

    # Re-validate every line against fresh DB state (§13.1) — pricing does not check variant stock.
    # Design lines carry no variant; they are re-validated inside ``pricing.quote`` below (the
    # design validator, Rule 3), so they are skipped here.
    #
    # An §9 upload line is re-validated here **again**, not merely at cart-add: the file may have
    # been found infected since, and the shop may have moved a threshold, so the warnings the
    # customer accepted are recomputed against the size actually ordered before the order is
    # accepted. The results are kept — they are what gets frozen below, so the snapshot records the
    # findings this checkout saw rather than a second, later reading of the same file.
    artwork_by_item: dict[uuid.UUID, cart_service.ValidatedArtwork] = {}
    for item in cart.items:
        if item.design_id is None:
            variant = await cart_service._validate_variant(
                db, item.product_variant_id, item.quantity
            )
            validated = await cart_service._validate_upload_line(
                db,
                owner,
                variant,
                item.uploaded_asset_id,
                # What the customer accepted, read off the asset where cart-add recorded it (D10) —
                # there is no request field here to take it from, and there must not be: checkout
                # is not a place a fresh acknowledgement can be given.
                item.uploaded_asset.acknowledged_warnings or ()
                if item.uploaded_asset is not None
                else (),
            )
            if validated is not None:
                artwork_by_item[item.id] = validated

    # Resolve how the order leaves the shop — pickup by rate, delivery by address → zone → rate —
    # and refuse a payment method that belongs to the other one (Rule 4 — all from DB rows).
    rate, zone = await _resolve_fulfilment(db, request)

    # Re-price from scratch (Rule 2, §4). Shipping is costed against the recomputed subtotal.
    coupon_code = cart.coupon.code if cart.coupon is not None else None
    breakdown = await pricing.quote(
        db,
        redis,
        cart_service._quote_request(cart, coupon_code=coupon_code),
        use_cache=False,
        asset_owner=cart_service.asset_owner_of(cart),
    )
    shipping_cost = shipping._rate_cost(rate, breakdown.subtotal)
    grand_total = breakdown.grand_total + shipping_cost

    # §4: the client's displayed total must match the freshly recomputed one, else re-confirm (409).
    if request.expected_grand_total != grand_total:
        raise PriceChanged(
            breakdown.model_copy(update={"shipping": shipping_cost, "grand_total": grand_total}),
            grand_total,
        )

    # §7 item 4 — the N derived designs, materialised **here**, inside the transaction that freezes
    # the order (phase-6 Q6). Before the order graph exists, because `materialise_units` flushes and
    # a half-built `Order` must not be pushed out mid-construction. A row that fails its verdict
    # raises `personalization.RowRejected` with that row's own code and index, and the request rolls
    # back with no order, no design and no `entry.design_id` written (§13.1 — reject, never silently
    # drop a graduate from the class).
    units_by_item: dict[uuid.UUID, list[personalization.DerivedUnit]] = {}
    rosters: list[PersonalizationSet] = []
    for item in cart.items:
        if item.personalization_set_id is None:
            continue
        roster, _, units = await personalization.materialise_units(
            db, cart_service._design_owner_of(owner), item.personalization_set_id
        )
        units_by_item[item.id] = units
        rosters.append(roster)

    # The COD cap is a term of the delivery zone (§10); a collected order has no zone and no COD.
    cod = await shipping._resolve_cod(db, zone) if zone is not None else None
    is_pickup = zone is None

    order = Order(
        user_id=owner.user_id,
        order_number=await _next_order_number(db),
        customer_name=request.customer_name,
        customer_email=request.customer_email,
        customer_phone=request.customer_phone,
        customer_phone_alt=request.customer_phone_alt,
        language=request.language,
        shipping_address=(
            None
            if is_pickup or request.shipping_address is None
            else _address_snapshot(request.shipping_address)
        ),
        shipping_method=_pick(rate.name_ar, rate.name_en, request.language) or rate.rate_type.value,
        status=OrderStatus.awaiting_payment,
        payment_method=request.payment_method,
        subtotal=breakdown.subtotal,
        shipping_total=shipping_cost,
        tax=breakdown.tax,
        discount=breakdown.discount,
        grand_total=grand_total,
        # §4's "if requested", frozen from the cart the breakdown above was priced from — so the
        # order records what it was sold as, not what `pricing.rush_fee` says months later (§3).
        is_rush=cart.is_rush,
    )
    db.add(order)

    # The request is built from ``_sorted_items`` and ``quote()`` preserves order, so priced lines
    # align with the sorted items by position — robust for design lines, which can't be keyed by
    # ``variant_id`` (both carry ``None``). Mirrors ``cart.price_cart``.
    for item, line in zip(cart_service._sorted_items(cart), breakdown.lines, strict=True):
        if item.design_id is not None:
            # Configured-design line: freeze the design as the Phase-4 render source (§6). The
            # ``design_json`` snapshot is a re-editing record only (Rule 1) — never rendered here.
            design = item.design
            stole = design.stole_base
            units = units_by_item.get(item.id)
            personalization_snapshot = (
                _freeze_personalization(item.personalization_set_id, design, units)
                if units is not None
                else None
            )
            order.items.append(
                OrderItem(
                    product_variant_id=None,
                    design_id=design.id,
                    product_snapshot={
                        "type": "configured_stole",
                        "stole_base_id": design.stole_base_id,
                        "stole_name_ar": stole.name_ar,
                        "stole_name_en": stole.name_en,
                        "hex": stole.hex,
                        "method": design.method.value,
                        # A personalised line says so in the snapshot the admin table and the
                        # documents read (§11), without their having to open `design_json`.
                        **(
                            {
                                "personalization": {
                                    "set_id": str(item.personalization_set_id),
                                    "fields": personalization_snapshot["fields"],
                                    "unit_count": len(units),
                                }
                            }
                            if personalization_snapshot is not None
                            else {}
                        ),
                    },
                    design_json={
                        "canvas_json": design.canvas_json,
                        "stole_base_id": design.stole_base_id,
                        "method": design.method.value,
                        # The panel geometry the design was validated against (§5.4), frozen rather
                        # than looked up at render time: object coordinates are absolute canvas
                        # millimetres, so a later edit to the style — or re-cutting this stole in a
                        # different one — would move ink on an order already placed (Rule 3,
                        # Phase-4 T10). The snapshot is self-contained: every dimension, role and
                        # text behaviour the renderer needs, with no live row dereferenced.
                        **stole_layout.freeze_style(stole.style),
                        # …the customer's own answers, on a guided order (T43), so the shop reads
                        # what was asked for however much the artwork is adjusted afterwards.
                        **({"brief": design.brief} if design.brief else {}),
                        # …and, on a class order, the N substituted canvases beside it (§7 item 4).
                        **(
                            {"personalization": personalization_snapshot}
                            if personalization_snapshot is not None
                            else {}
                        ),
                    },
                    price_breakdown=line.model_dump(),
                    quantity=item.quantity,
                    unit_price=line.unit_price,
                    line_total=line.line_total,
                )
            )
            continue
        variant = item.variant
        product = variant.product
        artwork = artwork_by_item.get(item.id)
        order.items.append(
            OrderItem(
                product_variant_id=variant.id,
                design_id=None,
                uploaded_asset_id=item.uploaded_asset_id,
                artwork_snapshot=_freeze_artwork(artwork) if artwork is not None else None,
                product_snapshot={
                    "product_id": product.id,
                    "slug": product.slug,
                    "name_ar": product.name_ar,
                    "name_en": product.name_en,
                    "type": product.type.value,
                    "variant_sku": variant.sku,
                    "variant_attributes": variant.attributes,
                },
                design_json=None,
                price_breakdown=line.model_dump(),
                quantity=item.quantity,
                unit_price=line.unit_price,
                line_total=line.line_total,
            )
        )

    # Initial lifecycle transition (§8). Appended now, while the order graph is still transient, so
    # the collection isn't lazy-loaded after the payment step below flushes the order.
    order.events.append(
        OrderEvent(
            from_status=OrderStatus.draft,
            to_status=OrderStatus.awaiting_payment,
            actor="customer",
        )
    )

    # Initiate payment behind the provider interface (§10). The provider sets ``payment_status``
    # and, for COD, rejects an over-cap order; the card stub raises (inert seam). No method adds a
    # surcharge, so the amount collected is the grand total however it is paid (§2, dirham).
    payment = Payment(method=request.payment_method, amount=grand_total)
    order.payment = payment
    provider = get_payment_provider(request.payment_method)
    initiation = await provider.initiate(
        db,
        PaymentContext(
            order=order,
            payment=payment,
            cod_max_total=cod.max_total if cod is not None else None,
        ),
    )

    # The coupon usage increment T4 deferred to checkout (Rule 4 — the cap is enforced in pricing).
    if cart.coupon is not None:
        cart.coupon.used_count += 1

    # The class link stops accepting names (decided with the product owner, 2026-08-31). The order
    # is frozen: a name arriving after this point would never be manufactured, and the classmate who
    # typed it would get no signal that they were too late. The rep still sees the roster.
    for roster in rosters:
        roster.entries_open = False

    # Consume the cart so the same lines can't be checked out twice.
    for item in list(cart.items):
        await db.delete(item)
    cart.coupon_id = None
    # The rush request belonged to this order, like the coupon. Left set, the customer's next order
    # would be rushed — and charged for it — without their having asked.
    cart.is_rush = False

    await db.flush()

    # Confirmation notification (§10/§12). Enqueued here, post-flush, so the order's attributes
    # are populated; the worker (T3) renders + delivers off the request path. The job carries the
    # order fields as context and never reads the DB, so it is safe before this transaction
    # commits. A post-commit outbox is a Phase-7 refinement.
    enqueue_notification(
        channel=NotificationChannelKind.whatsapp,
        template=_CONFIRMATION_TEMPLATE,
        recipient=request.customer_phone,
        context={"order_number": order.order_number, "customer_name": request.customer_name},
        locale=request.language,
    )

    return CheckoutResponse(
        order_number=order.order_number,
        status=order.status.value,
        payment_status=order.payment_status.value,
        payment_method=order.payment_method.value,
        subtotal=order.subtotal,
        discount=order.discount,
        tax=order.tax,
        shipping_total=order.shipping_total,
        grand_total=order.grand_total,
        amount_due=payment.amount,
        currency=breakdown.currency,
        payment_instructions=initiation.instructions,
    )
