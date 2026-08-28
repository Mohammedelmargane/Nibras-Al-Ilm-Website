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
and the itemised ``price_breakdown`` so the order never dereferences live catalogue rows. The
initial ``draft → awaiting_payment`` transition writes an ``OrderEvent`` (§8). The order number is
allocated race-free from a per-year counter (Q8). Web-agnostic — the router owns HTTP, maps these
domain errors to ``{"code": …}`` and commits once.
"""

from __future__ import annotations

from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.commerce import ShippingRate, ShippingRateType
from app.models.order import (
    Order,
    OrderEvent,
    OrderItem,
    OrderNumberCounter,
    OrderStatus,
)
from app.models.payment import Payment
from app.schemas.checkout import CheckoutAddress, CheckoutRequest, CheckoutResponse
from app.schemas.pricing import PriceBreakdown
from app.services import cart as cart_service
from app.services import pricing, shipping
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

    # Re-validate every line against fresh DB state (§13.1) — pricing does not check variant stock.
    # Design lines carry no variant; they are re-validated inside ``pricing.quote`` below (the T5
    # design validator, Rule 3), so they are skipped here.
    for item in cart.items:
        if item.design_id is None:
            await cart_service._validate_variant(db, item.product_variant_id, item.quantity)

    # Resolve the delivery zone + the chosen rate (Rule 4 — all from DB rows).
    zone = await shipping.resolve_zone(
        db, city=request.shipping_address.city, region=request.shipping_address.region
    )
    rate = _select_rate(list(zone.rates), request.shipping_rate_id)

    # Re-price from scratch (Rule 2, §4). Shipping is costed against the recomputed subtotal.
    coupon_code = cart.coupon.code if cart.coupon is not None else None
    breakdown = await pricing.quote(
        db, redis, cart_service._quote_request(cart, coupon_code=coupon_code), use_cache=False
    )
    shipping_cost = shipping._rate_cost(rate, breakdown.subtotal)
    grand_total = breakdown.grand_total + shipping_cost

    # §4: the client's displayed total must match the freshly recomputed one, else re-confirm (409).
    if request.expected_grand_total != grand_total:
        raise PriceChanged(
            breakdown.model_copy(update={"shipping": shipping_cost, "grand_total": grand_total}),
            grand_total,
        )

    cod = await shipping._resolve_cod(db, zone)
    is_pickup = rate.rate_type == ShippingRateType.pickup

    order = Order(
        user_id=owner.user_id,
        order_number=await _next_order_number(db),
        customer_name=request.customer_name,
        customer_email=request.customer_email,
        customer_phone=request.customer_phone,
        language=request.language,
        shipping_address=None if is_pickup else _address_snapshot(request.shipping_address),
        shipping_method=_pick(rate.name_ar, rate.name_en, request.language) or rate.rate_type.value,
        status=OrderStatus.awaiting_payment,
        payment_method=request.payment_method,
        subtotal=breakdown.subtotal,
        shipping_total=shipping_cost,
        tax=breakdown.tax,
        discount=breakdown.discount,
        grand_total=grand_total,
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
                    },
                    design_json={
                        "canvas_json": design.canvas_json,
                        "stole_base_id": design.stole_base_id,
                        "method": design.method.value,
                        # The platen the design was validated against (§5.4). Frozen, not looked up
                        # at render time: a later edit to the stole's print area must not change
                        # what an already-placed order prints (Rule 3, Phase-4 T10).
                        "print_area_width_mm": stole.print_area_width_mm,
                        "print_area_height_mm": stole.print_area_height_mm,
                        # The panel layout the coordinates mean something in (`core/panels`), frozen
                        # for the same reason and doubly so: without it an object's `left` cannot
                        # be resolved to the panel it prints on, so a later change to the stole's
                        # panel count would silently re-assign a paid order's geometry to another
                        # pressing.
                        "panel_count": stole.panel_count,
                        "panel_gap_mm": stole.panel_gap_mm,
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
        order.items.append(
            OrderItem(
                product_variant_id=variant.id,
                design_id=None,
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
    # and, for COD, the surcharge (rejecting an over-cap order); the card stub raises (inert seam).
    payment = Payment(method=request.payment_method, amount=grand_total, surcharge=0)
    order.payment = payment
    provider = get_payment_provider(request.payment_method)
    initiation = await provider.initiate(
        db,
        PaymentContext(
            order=order,
            payment=payment,
            cod_surcharge=cod.surcharge,
            cod_max_total=cod.max_total,
        ),
    )
    # The amount actually collected includes any COD surcharge (§2 — integer dirham).
    payment.amount = grand_total + payment.surcharge

    # The coupon usage increment T4 deferred to checkout (Rule 4 — the cap is enforced in pricing).
    if cart.coupon is not None:
        cart.coupon.used_count += 1

    # Consume the cart so the same lines can't be checked out twice.
    for item in list(cart.items):
        await db.delete(item)
    cart.coupon_id = None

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
        cod_surcharge=payment.surcharge,
        amount_due=payment.amount,
        currency=breakdown.currency,
        payment_instructions=initiation.instructions,
    )
