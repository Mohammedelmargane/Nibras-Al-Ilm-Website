"""Order tracking service — read an order back for its owner (SPEC §8, §11, §13.8).

The read counterpart to the T8 checkout write. A guest proves ownership with **order number +
phone** (§13.8 — never the number alone); a registered customer reads their own orders directly.
Web-agnostic: the router owns HTTP, resolves the session/grant, and maps :class:`OrderNotFound` to
a **single generic 404** so a wrong phone and an unknown number are indistinguishable (no
enumeration leak). Nothing here recomputes money — the totals and the itemised breakdown are the
frozen snapshots the order already carries (Rule 2).

Guest ``GET`` access is gated by a short-lived Redis grant written on a successful lookup
(``order:lookup:{session_id}:{order_number}``), so a guest can refresh/bookmark the tracking page
within their session without re-entering the phone. There is no token crypto — the grant reuses the
existing server-side session + Redis infra.
"""

from __future__ import annotations

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.order import Order, OrderItem
from app.schemas.order import (
    OrderArtworkOut,
    OrderDetailOut,
    OrderEventOut,
    OrderItemOut,
    OrderPersonalizationOut,
    OrderUnitOut,
)
from app.schemas.pricing import CurrencyOut, PriceComponent
from app.schemas.upload import PreflightFindingOut
from app.services.catalogue import _pick

_GRANT_PREFIX = "order:lookup:"


class OrderNotFound(Exception):
    """The order does not exist, or the supplied phone does not match — deliberately one error.

    Both the unknown-order and wrong-phone cases raise this so the router returns an identical
    ``404`` and a caller cannot probe which order numbers exist (§13.8 anti-enumeration).
    """


async def load_order(db: AsyncSession, order_number: str) -> Order | None:
    """Load an order by its number with items + the ordered event timeline eager-loaded."""
    return await db.scalar(
        select(Order)
        .where(Order.order_number == order_number)
        .options(selectinload(Order.items), selectinload(Order.events))
    )


async def load_order_with_payment(db: AsyncSession, order_number: str) -> Order | None:
    """Load an order by number with its :class:`Payment` sidecar eager-loaded (receipt upload).

    The receipt route needs the payment row to store the proof URL on it; eager-loading avoids a
    lazy load under async (``MissingGreenlet``).
    """
    return await db.scalar(
        select(Order).where(Order.order_number == order_number).options(selectinload(Order.payment))
    )


async def lookup_order(db: AsyncSession, *, order_number: str, phone: str) -> Order:
    """Resolve an order from **number + phone** (§13.8), else :class:`OrderNotFound` (generic)."""
    order = await load_order(db, order_number)
    if order is None or order.customer_phone.strip() != phone.strip():
        raise OrderNotFound(order_number)
    return order


def _grant_key(session_id: str, order_number: str) -> str:
    return f"{_GRANT_PREFIX}{session_id}:{order_number}"


async def grant_lookup_access(redis: Redis, session_id: str, order_number: str) -> None:
    """Grant this session read access to ``order_number`` (TTL matches the session lifetime)."""
    await redis.set(
        _grant_key(session_id, order_number),
        "1",
        ex=settings.session_ttl_seconds,
    )


async def has_lookup_access(redis: Redis, session_id: str, order_number: str) -> bool:
    """Whether this session has a live lookup grant for ``order_number``."""
    return bool(await redis.exists(_grant_key(session_id, order_number)))


def _personalization_detail(item: OrderItem) -> OrderPersonalizationOut | None:
    """§7's roster for one line, read off the **frozen** snapshot (Rule 3, phase-6 Q6).

    The source is ``design_json['personalization']``, written once inside the checkout transaction
    by ``services.checkout._freeze_personalization``. Deliberately *not* the live
    ``PersonalizationEntry`` rows: those stay editable after the order is placed, and a tracking
    page that dereferenced them would show the customer a roster that no longer matches the stoles
    being pressed — the same reason production never reads them.

    Only the two fields the customer needs come across; the substituted canvases beside them in the
    snapshot are left where they are (see :class:`~app.schemas.order.OrderPersonalizationOut`).
    Sorted by ``unit_index`` so the list reads in the order the ZIP's folders do, whatever order the
    snapshot happens to hold them in.
    """
    snapshot = (item.design_json or {}).get("personalization")
    if not isinstance(snapshot, dict):
        return None
    units = [unit for unit in snapshot.get("units", []) if isinstance(unit, dict)]
    return OrderPersonalizationOut(
        fields=list(snapshot.get("fields") or []),
        unit_count=len(units),
        units=[
            OrderUnitOut(
                unit_index=unit.get("unit_index", 0),
                field_values=unit.get("field_values") or {},
            )
            for unit in sorted(units, key=lambda unit: unit.get("unit_index", 0))
        ],
    )


def _artwork_detail(item: OrderItem) -> OrderArtworkOut | None:
    """§9's artwork for one line, read off the **frozen** snapshot (Rule 3, D10).

    Deliberately *not* the live ``UploadedAsset``: that row keeps changing after the order is
    placed — a re-run preflight, a recalibrated threshold, a quarantine — and a tracking page that
    dereferenced it would answer "what do the warnings say now" to a customer asking what they
    agreed to. The same reason the personalisation block beside it reads the snapshot.
    """
    snapshot = item.artwork_snapshot
    if not isinstance(snapshot, dict):
        return None
    acknowledgement = snapshot.get("acknowledgement") or {}
    return OrderArtworkOut(
        filename=snapshot.get("original_filename") or "",
        findings=[
            PreflightFindingOut(
                code=finding.get("code", ""),
                severity=finding.get("severity", ""),
                detail=finding.get("detail") or {},
            )
            for finding in snapshot.get("findings") or []
            if isinstance(finding, dict)
        ],
        acknowledged=list(acknowledgement.get("codes") or []),
        acknowledged_at=acknowledgement.get("at"),
        ordered_size=snapshot.get("ordered_size"),
    )


def _item_detail(item: OrderItem, *, locale: str) -> OrderItemOut:
    snapshot = item.product_snapshot
    breakdown = item.price_breakdown or {}
    return OrderItemOut(
        product_name=_pick(snapshot.get("name_ar"), snapshot.get("name_en"), locale) or "",
        product_slug=snapshot.get("slug", ""),
        variant_sku=snapshot.get("variant_sku"),
        variant_attributes=snapshot.get("variant_attributes") or {},
        quantity=item.quantity,
        unit_price=item.unit_price,
        line_total=item.line_total,
        components=[PriceComponent(**c) for c in breakdown.get("components", [])],
        personalization=_personalization_detail(item),
        artwork=_artwork_detail(item),
    )


def build_detail(order: Order, *, locale: str, currency: CurrencyOut) -> OrderDetailOut:
    """Assemble the tracking response from the frozen order graph (Rule 2 — nothing recomputed)."""
    return OrderDetailOut(
        order_number=order.order_number,
        status=order.status.value,
        payment_status=order.payment_status.value,
        payment_method=order.payment_method.value,
        customer_name=order.customer_name,
        language=order.language,
        shipping_method=order.shipping_method,
        shipping_address=order.shipping_address,
        waybill_number=order.waybill_number,
        subtotal=order.subtotal,
        discount=order.discount,
        tax=order.tax,
        shipping_total=order.shipping_total,
        grand_total=order.grand_total,
        currency=currency,
        created_at=order.created_at,
        items=[_item_detail(item, locale=locale) for item in order.items],
        events=[
            OrderEventOut(
                from_status=event.from_status.value if event.from_status is not None else None,
                to_status=event.to_status.value,
                actor=event.actor,
                note=event.note,
                created_at=event.created_at,
            )
            for event in order.events
        ],
    )
