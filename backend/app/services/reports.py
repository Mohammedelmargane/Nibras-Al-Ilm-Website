"""§11 reporting aggregation — what sold, over a period (SPEC §11, §4, phase-7 T17).

§11 asks for five figures: *"revenue by period, top products, method mix, average order value,
abandoned configurator sessions"*. Until now nothing in the codebase read orders in aggregate —
``services/admin_orders`` lists and filters them one at a time — so the shop could answer "what is
this order" and not "what sold last month". This module answers the second question and only that;
the dashboard that renders it is T18.

Web-agnostic, like every other service: it takes a window and returns a view object. The router
owns HTTP, maps the two domain errors to ``{"code": …}``, and serialises.

**Rule 2, and it is the whole design constraint here.** Every figure is a sum of **frozen**
columns — ``Order.grand_total`` for revenue, ``OrderItem.line_total`` / ``quantity`` for the line
metrics — written once at checkout by the T3 pricing engine. ``PricingService`` is never called
from this module and must never be: a report that recomputed revenue from live rules would
disagree with what the customer actually paid, which is the one thing a revenue report may not do.
Re-pricing an order from 2026-08 under 2026-09's tiers is not a report, it is a different number.

**What counts as revenue: ``payment_status = paid``, on ``grand_total``** (product owner,
2026-09-09). Money actually taken, on the total the customer was actually charged — shipping, tax
and discount included — so the figure reconciles against a bank statement. A refund stamps
``PaymentStatus.refunded`` (``services/payments/*.py``), so refunded orders leave the report on
their own; this deliberately avoids an explicit §8 status list, which would be a second copy of the
lifecycle to keep in sync every time the machine changes.

**Rule 4.** Six ``Setting`` rows and no constants: the period presets the selector offers, the
default window, the range ceiling, the top-N limit, the abandonment threshold, and the reporting
timezone. All read through ``services/render/settings``'s forgiving readers — a shop that has not
recorded a number, or has recorded a broken one, gets the platform default rather than a 500.

**The reporting timezone, which is the one new concept.** Every other date in this codebase is UTC
and no other feature buckets by calendar day. This one does, and it is the difference between a
correct daily revenue figure and a subtly wrong one: with UTC buckets every sale between 00:00 and
02:00 local time is filed under the previous day, and month boundaries move with it. So the range
bounds *and* the buckets both resolve through ``reports.timezone``. ``from``/``to`` are calendar
dates **in that zone**, converted to UTC instants for the filter; the response echoes the zone back
so the boundary is auditable rather than implicit.

**D2, unconditionally.** No function here reads or returns a customer name, phone, email or
address, and none ever should: *"customer PII is never exposed to any non-admin role … it governs
the shape of the T17/T18 reporting surface"* (``docs/decisions/phase-7-decisions.md`` D2). The rule
was written for this surface while it was still unbuilt. A report answers *what sold*, not *who
bought it*, and it is asserted against the serialised response in ``test_reports``.

**Where a label comes from, and why it is not the frozen one.** The *numbers* are frozen; the
*names beside them* are read live from the catalogue, falling back to the frozen snapshot when the
row is gone. Two reasons, both about the aggregate rather than the line: a product renamed
mid-period would otherwise rank as two separate rows summing to neither's real total, and the
frozen design-line snapshot carries a stole's colour but not its cut, so three pairs of the same
colour in different styles would all read as "Navy". Grouping is on the **frozen id**, so the
arithmetic is unaffected either way — only the word next to it changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Integer, cast, func, select

from app.models.cart import CartItem
from app.models.catalogue import Product
from app.models.configurator import StoleBase
from app.models.design import Design
from app.models.order import Order, OrderItem, PaymentStatus
from app.models.personalization import PersonalizationEntry
from app.schemas.pricing import CurrencyOut
from app.schemas.reports import ReportGranularity, TopSellerKind
from app.services.pricing import resolve_currency
from app.services.render.settings import load_setting_values, to_int

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.ext.asyncio import AsyncSession

# --- The six §11 reporting rows (Rule 4) --------------------------------------------------------

#: Day-counts the T18 period selector offers. A row rather than a TypeScript array beside a Python
#: tuple — the same drift the §9 accepted-type list exists to prevent (phase-7 plan, Rule 4).
PERIOD_PRESETS_SETTING = "reports.period_presets"
#: The window used when the caller names no range at all.
DEFAULT_PERIOD_SETTING = "reports.default_period_days"
#: The widest window that may be asked for. Not a performance tuning knob so much as the guard that
#: stops an open-ended range from aggregating the shop's entire history on one dashboard load.
MAX_RANGE_SETTING = "reports.max_range_days"
#: The N in §11's "top products".
TOP_PRODUCTS_LIMIT_SETTING = "reports.top_products_limit"
#: Q8's staleness window: how long a design must sit untouched before it counts as given up on.
ABANDONED_AFTER_SETTING = "reports.abandoned_after_days"
#: The zone the shop's calendar days are measured in (see the module docstring).
TIMEZONE_SETTING = "reports.timezone"

DEFAULT_PERIOD_PRESETS = (7, 30, 90, 365)
DEFAULT_PERIOD_DAYS = 30
DEFAULT_MAX_RANGE_DAYS = 366
DEFAULT_TOP_PRODUCTS_LIMIT = 10
DEFAULT_ABANDONED_AFTER_DAYS = 7
DEFAULT_TIMEZONE = "Africa/Tripoli"


class ReportError(Exception):
    """Base class for the reporting surface's domain errors."""


class RangeInvalid(ReportError):
    """``from`` falls after ``to`` — a window with no days in it."""


class RangeTooLong(ReportError):
    """The requested window is wider than ``reports.max_range_days``."""


# --- View objects -------------------------------------------------------------------------------
# Plain dataclasses rather than the Pydantic schemas, so the aggregation is testable without a
# response model and the wire contract stays in `schemas/reports` (the shape `services/inventory`
# uses). Field names mirror the schema so `model_validate` maps straight across.


@dataclass(slots=True, frozen=True)
class ReportRange:
    from_date: date
    to_date: date
    granularity: ReportGranularity
    timezone: str


@dataclass(slots=True, frozen=True)
class RevenueBucket:
    start: date
    revenue: int
    orders: int


@dataclass(slots=True, frozen=True)
class Revenue:
    buckets: list[RevenueBucket]
    total: int
    order_count: int
    average_order_value: int


@dataclass(slots=True, frozen=True)
class TopSeller:
    kind: TopSellerKind
    id: int
    name_ar: str
    name_en: str
    revenue: int
    units: int
    style_name_ar: str | None = None
    style_name_en: str | None = None


@dataclass(slots=True, frozen=True)
class MethodMix:
    method: str
    revenue: int
    units: int


@dataclass(slots=True, frozen=True)
class AbandonedStole:
    stole_base_id: int
    name_ar: str
    name_en: str
    style_name_ar: str
    style_name_en: str
    count: int


@dataclass(slots=True, frozen=True)
class AbandonedMethod:
    method: str
    count: int


@dataclass(slots=True, frozen=True)
class Abandoned:
    count: int
    threshold_days: int
    by_stole: list[AbandonedStole] = field(default_factory=list)
    by_method: list[AbandonedMethod] = field(default_factory=list)


@dataclass(slots=True, frozen=True)
class ReportsView:
    range: ReportRange
    period_presets: list[int]
    currency: CurrencyOut
    revenue: Revenue
    top_products: list[TopSeller]
    method_mix: list[MethodMix]
    abandoned: Abandoned


# --- Setting readers ----------------------------------------------------------------------------


def _resolve_zone(raw: str | None) -> tuple[ZoneInfo, str]:
    """The reporting zone and **the name actually used**, falling back to UTC on a bad row.

    Forgiving like every other calibration reader: a mistyped row must not take the whole dashboard
    down. Resolving the *name* here rather than only the ``ZoneInfo`` is the point — the same
    string is handed to Postgres' ``timezone()`` in the bucket expression, and a name Python
    quietly fell back on but the database still received would raise there instead, which is the
    500 this fallback exists to prevent. The response echoes the resolved name, so a shop reading
    buckets it does not recognise can see that its row was not understood.
    """
    name = (raw or "").strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(name), name
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC"), "UTC"


def _presets(raw: str | None) -> list[int]:
    """Parse the comma-separated preset row, dropping anything that is not a positive day count."""
    if raw is None:
        return list(DEFAULT_PERIOD_PRESETS)
    values: list[int] = []
    for part in raw.split(","):
        try:
            days = int(part.strip())
        except ValueError:
            continue
        if days > 0 and days not in values:
            values.append(days)
    return values or list(DEFAULT_PERIOD_PRESETS)


@dataclass(slots=True, frozen=True)
class _Config:
    """The six rows, read once per request."""

    presets: list[int]
    default_period_days: int
    max_range_days: int
    top_products_limit: int
    abandoned_after_days: int
    #: The zone that was actually resolved — never the raw row, which may not name a real zone.
    zone_name: str
    zone: ZoneInfo


async def _config(db: AsyncSession) -> _Config:
    values = await load_setting_values(
        db,
        (
            PERIOD_PRESETS_SETTING,
            DEFAULT_PERIOD_SETTING,
            MAX_RANGE_SETTING,
            TOP_PRODUCTS_LIMIT_SETTING,
            ABANDONED_AFTER_SETTING,
            TIMEZONE_SETTING,
        ),
    )
    zone, zone_name = _resolve_zone(values.get(TIMEZONE_SETTING))
    return _Config(
        presets=_presets(values.get(PERIOD_PRESETS_SETTING)),
        default_period_days=to_int(values.get(DEFAULT_PERIOD_SETTING), DEFAULT_PERIOD_DAYS),
        max_range_days=to_int(values.get(MAX_RANGE_SETTING), DEFAULT_MAX_RANGE_DAYS),
        top_products_limit=to_int(
            values.get(TOP_PRODUCTS_LIMIT_SETTING), DEFAULT_TOP_PRODUCTS_LIMIT
        ),
        abandoned_after_days=to_int(
            values.get(ABANDONED_AFTER_SETTING), DEFAULT_ABANDONED_AFTER_DAYS
        ),
        zone_name=zone_name,
        zone=zone,
    )


# --- The window ---------------------------------------------------------------------------------


def _resolve_range(
    *,
    from_date: date | None,
    to_date: date | None,
    granularity: ReportGranularity,
    config: _Config,
    now: datetime,
) -> ReportRange:
    """Fill in the half of the window the caller left out, then refuse an impossible one.

    Both bounds are **inclusive calendar dates in the reporting zone**: "1 September to 9
    September" is nine days, the last of them whole. That is how a shop says a period out loud, and
    an exclusive end date is the classic off-by-one in a revenue report.
    """
    zone = config.zone
    resolved_to = to_date or now.astimezone(zone).date()
    span = max(config.default_period_days, 1)
    resolved_from = from_date or resolved_to - timedelta(days=span - 1)
    if resolved_from > resolved_to:
        raise RangeInvalid
    if (resolved_to - resolved_from).days + 1 > config.max_range_days:
        raise RangeTooLong
    return ReportRange(
        from_date=resolved_from,
        to_date=resolved_to,
        granularity=granularity,
        timezone=config.zone_name,
    )


async def shop_timezone(db: AsyncSession) -> tuple[ZoneInfo, str]:
    """The shop's calendar zone (``reports.timezone``) and the name actually resolved (D30).

    Public because the reporting dashboard is no longer the only screen that buckets by calendar
    day: §11's production-day queue asks the same question, and "which day is it in this shop"
    must have exactly one answer. Forgiving in the same way :func:`_config` is — an unresolvable
    row falls back to UTC rather than 500-ing the screen that reads it.
    """
    values = await load_setting_values(db, (TIMEZONE_SETTING,))
    return _resolve_zone(values.get(TIMEZONE_SETTING))


def day_bounds(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """One local calendar day as a half-open ``[start, end)`` pair of UTC instants.

    The primitive under both day-bucketing callers. A range comparison rather than a
    ``date(timezone(...))`` expression on purpose: it reads the timestamp column directly, so an
    index on it is usable, and it keeps the zone arithmetic in Python where the fallback above
    already guarantees a real zone.
    """
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
    return start.astimezone(UTC), end.astimezone(UTC)


def _instants(window: ReportRange, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """The window's inclusive local dates as a half-open ``[start, end)`` pair of UTC instants.

    Half-open at the top so the last day is included whole without naming 23:59:59.999999 — the
    boundary that eventually drops a sale placed in the final second.
    """
    # Both ends through the same primitive the queue uses, so a window and a day cannot disagree
    # about where a shop's midnight falls.
    start, _ = day_bounds(window.from_date, zone)
    _, end = day_bounds(window.to_date, zone)
    return start, end


def _round_half_even(value: Decimal) -> int:
    """Round a dirham amount to a whole minor unit using banker's rounding (§4).

    The same rule the pricing engine rounds every fractional term with; an average is the only
    division this module performs, so it is the only place it is needed.
    """
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


# --- The five aggregations ----------------------------------------------------------------------


async def _revenue(
    db: AsyncSession,
    *,
    start: datetime,
    end: datetime,
    granularity: ReportGranularity,
    zone_name: str,
) -> Revenue:
    """§11's *"revenue by period"* and *"average order value"*, from frozen order totals (Rule 2).

    ``granularity`` reaches ``date_trunc`` as a bound parameter and is a ``Literal`` on the way in,
    so the three grains are the three the schema names and nothing else — no SQL is composed from
    caller text (§13.7). Postgres weeks start Monday (ISO 8601); that is deliberate and not
    configurable, because a report that let two screens disagree about where a week begins would
    show two different totals for the same takings.
    """
    bucket = func.date_trunc(granularity, func.timezone(zone_name, Order.created_at))
    rows = await db.execute(
        select(
            bucket.label("bucket"),
            func.sum(Order.grand_total).label("revenue"),
            func.count(Order.id).label("orders"),
        )
        .where(
            Order.payment_status == PaymentStatus.paid,
            Order.created_at >= start,
            Order.created_at < end,
        )
        .group_by(bucket)
        .order_by(bucket)
    )
    buckets = [
        RevenueBucket(start=row.bucket.date(), revenue=int(row.revenue), orders=int(row.orders))
        for row in rows.all()
    ]
    total = sum(b.revenue for b in buckets)
    order_count = sum(b.orders for b in buckets)
    # Zero rather than null on an empty period: a tile reading 0 is honest about a month with no
    # orders, and leaves the view layer no division to guard.
    average = _round_half_even(Decimal(total) / Decimal(order_count)) if order_count else 0
    return Revenue(
        buckets=buckets, total=total, order_count=order_count, average_order_value=average
    )


def _paid_line_filters(start: datetime, end: datetime) -> list:
    """The line-level equivalent of the revenue filter: items of paid orders inside the window.

    The window is measured on the **order's** ``created_at``, not the item's, so every line of an
    order falls in the same period as the order's own revenue. Two lines of one basket landing in
    different months is how a method mix stops adding up to the revenue beside it.
    """
    return [
        Order.payment_status == PaymentStatus.paid,
        Order.created_at >= start,
        Order.created_at < end,
    ]


async def _top_products(
    db: AsyncSession, *, start: datetime, end: datetime, limit: int
) -> list[TopSeller]:
    """§11's *"top products"*, over both things the shop sells, by money **and** by units.

    **Two queries, not one query with a CASE.** A catalogue line and a configured-stole line group
    on different frozen keys held at different paths — ``product_snapshot['product_id']`` against
    ``product_snapshot['stole_base_id']`` — and each carries its own name pair. Written as one
    query that is a four-branch coalesce nobody can read; written as two it is two plain group-bys
    that are merged and ranked here. Configured stoles are in the ranking because they are the
    business: a "top products" report listing only the catalogue would omit what the shop is for.

    Ties break on id so the ranking is stable between two loads of the same period — a dashboard
    whose rows reorder on refresh reads as data changing when nothing has.
    """
    product_key = OrderItem.product_snapshot["product_id"].astext
    product_rows = await db.execute(
        select(
            cast(product_key, Integer).label("id"),
            # A frozen fallback label, used only when the catalogue row is gone (see below). `max`
            # picks one of the names the thing was sold under; which one is arbitrary and only
            # reachable for a deleted product that was also renamed.
            func.max(OrderItem.product_snapshot["name_ar"].astext).label("name_ar"),
            func.max(OrderItem.product_snapshot["name_en"].astext).label("name_en"),
            func.sum(OrderItem.line_total).label("revenue"),
            func.sum(OrderItem.quantity).label("units"),
        )
        .select_from(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(*_paid_line_filters(start, end), product_key.is_not(None))
        .group_by(product_key)
    )
    stole_key = OrderItem.product_snapshot["stole_base_id"].astext
    stole_rows = await db.execute(
        select(
            cast(stole_key, Integer).label("id"),
            func.max(OrderItem.product_snapshot["stole_name_ar"].astext).label("name_ar"),
            func.max(OrderItem.product_snapshot["stole_name_en"].astext).label("name_en"),
            func.sum(OrderItem.line_total).label("revenue"),
            func.sum(OrderItem.quantity).label("units"),
        )
        .select_from(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(*_paid_line_filters(start, end), stole_key.is_not(None))
        .group_by(stole_key)
    )

    products = product_rows.all()
    stoles = stole_rows.all()
    product_labels = await _product_labels(db, [row.id for row in products])
    stole_labels = await _stole_labels(db, [row.id for row in stoles])

    sellers: list[TopSeller] = []
    for row in products:
        live = product_labels.get(row.id)
        sellers.append(
            TopSeller(
                kind="product",
                id=row.id,
                name_ar=live[0] if live else row.name_ar or "",
                name_en=live[1] if live else row.name_en or "",
                revenue=int(row.revenue),
                units=int(row.units),
            )
        )
    for row in stoles:
        live = stole_labels.get(row.id)
        sellers.append(
            TopSeller(
                kind="stole",
                id=row.id,
                name_ar=live[0] if live else row.name_ar or "",
                name_en=live[1] if live else row.name_en or "",
                style_name_ar=live[2] if live else None,
                style_name_en=live[3] if live else None,
                revenue=int(row.revenue),
                units=int(row.units),
            )
        )
    sellers.sort(key=lambda s: (-s.revenue, -s.units, s.kind, s.id))
    return sellers[:limit]


async def _product_labels(db: AsyncSession, ids: Sequence[int]) -> dict[int, tuple[str, str]]:
    """Current catalogue names for the ranked products (see the module docstring on labels).

    Missing ids are simply absent: ``OrderItem`` carries **no** foreign key to the catalogue by
    design (an order outlives what it points at), so a hard-deleted product is an ordinary outcome
    here and the caller falls back to the frozen name.
    """
    if not ids:
        return {}
    rows = await db.execute(
        select(Product.id, Product.name_ar, Product.name_en).where(Product.id.in_(list(ids)))
    )
    return {row.id: (row.name_ar, row.name_en) for row in rows.all()}


async def _stole_labels(
    db: AsyncSession, ids: Sequence[int]
) -> dict[int, tuple[str, str, str, str]]:
    """Current colour **and cut** names for the ranked stole pairs.

    The cut is why this lookup exists at all: the frozen design-line snapshot records
    ``stole_name_*`` (the colour) and no style, so without it three pairs of the same colour in
    three different cuts would rank as three rows all labelled "Navy".
    """
    if not ids:
        return {}
    rows = await db.execute(select(StoleBase).where(StoleBase.id.in_(list(ids))))
    return {
        stole.id: (
            stole.colour.name_ar,
            stole.colour.name_en,
            stole.style.name_ar,
            stole.style.name_en,
        )
        for stole in rows.scalars().all()
    }


async def _method_mix(db: AsyncSession, *, start: datetime, end: datetime) -> list[MethodMix]:
    """§11's *"method mix"*, read off each line's frozen ``design_json['method']``.

    Deliberately the **same expression** ``admin_orders._has_print_method`` filters the §11 order
    queue on, so the report and the queue can never disagree about what counts as a vinyl job.

    Lines with no print method — catalogue products and §9 upload orders — are absent rather than
    bucketed as "none": they are not pressed, so they are not part of a press-method mix, and a
    third slice for them would make the two real shares unreadable.
    """
    method = OrderItem.design_json["method"].astext
    rows = await db.execute(
        select(
            method.label("method"),
            func.sum(OrderItem.line_total).label("revenue"),
            func.sum(OrderItem.quantity).label("units"),
        )
        .select_from(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(*_paid_line_filters(start, end), method.is_not(None))
        .group_by(method)
        .order_by(method)
    )
    return [
        MethodMix(method=row.method, revenue=int(row.revenue), units=int(row.units))
        for row in rows.all()
    ]


async def _abandoned(
    db: AsyncSession, *, start: datetime, end: datetime, threshold_days: int, now: datetime
) -> Abandoned:
    """§11's *"abandoned configurator sessions"* (Q8, answered 2026-09-09).

    A design that was **saved, never carted, never ordered, and then left alone** for longer than
    ``reports.abandoned_after_days``. Session-level telemetry — started-but-never-saved — does not
    exist anywhere in this system, and inventing it is a separate feature, not a line on a report.

    **The period is measured on ``updated_at``, not ``created_at``**, because the date being
    reported is the date they *gave up*: a design started in March and last touched in September
    was abandoned in September, and filing it under March would attribute the loss to a period
    nobody can act on any more.

    **Three referents are excluded, and the third is the trap.**
    ``personalization.materialise_units`` writes one real ``Design`` row per graduate, and not one
    of them is referenced by a cart line or an order item — the roster holds them through
    ``PersonalizationEntry.design_id``. Excluding only the cart and the order would report a
    *successful* sixty-name class order as **sixty abandoned sessions**, and the number would grow
    with the shop's best orders. The master design of an abandoned class order is still counted,
    once, which is correct: that customer really did give up.
    """
    cutoff = now - timedelta(days=max(threshold_days, 0))
    rows = await db.execute(
        select(
            Design.stole_base_id.label("stole_base_id"),
            Design.method.label("method"),
            func.count(Design.id).label("count"),
        )
        .where(
            Design.updated_at >= start,
            Design.updated_at < end,
            Design.updated_at < cutoff,
            ~select(CartItem.id).where(CartItem.design_id == Design.id).exists(),
            ~select(OrderItem.id).where(OrderItem.design_id == Design.id).exists(),
            ~select(PersonalizationEntry.id)
            .where(PersonalizationEntry.design_id == Design.id)
            .exists(),
        )
        .group_by(Design.stole_base_id, Design.method)
    )
    grouped = rows.all()
    if not grouped:
        return Abandoned(count=0, threshold_days=threshold_days)

    labels = await _stole_labels(db, [row.stole_base_id for row in grouped])
    by_stole: dict[int, int] = {}
    by_method: dict[str, int] = {}
    for row in grouped:
        by_stole[row.stole_base_id] = by_stole.get(row.stole_base_id, 0) + int(row.count)
        key = str(row.method.value if hasattr(row.method, "value") else row.method)
        by_method[key] = by_method.get(key, 0) + int(row.count)

    stoles = [
        AbandonedStole(
            stole_base_id=stole_base_id,
            # An abandoned design was never sold, so there is no snapshot to be faithful to and the
            # current name is the one the shop would recognise. A pair cannot be hard-deleted
            # (RESTRICT on both edges), so the fallback here is defensive, not expected.
            name_ar=labels.get(stole_base_id, ("", "", "", ""))[0],
            name_en=labels.get(stole_base_id, ("", "", "", ""))[1],
            style_name_ar=labels.get(stole_base_id, ("", "", "", ""))[2],
            style_name_en=labels.get(stole_base_id, ("", "", "", ""))[3],
            count=count,
        )
        for stole_base_id, count in by_stole.items()
    ]
    stoles.sort(key=lambda s: (-s.count, s.stole_base_id))
    methods = [AbandonedMethod(method=method, count=count) for method, count in by_method.items()]
    methods.sort(key=lambda m: (-m.count, m.method))
    return Abandoned(
        count=sum(by_stole.values()),
        threshold_days=threshold_days,
        by_stole=stoles,
        by_method=methods,
    )


# --- The entry point ----------------------------------------------------------------------------


async def reports_view(
    db: AsyncSession,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    granularity: ReportGranularity = "day",
    now: datetime | None = None,
) -> ReportsView:
    """Every §11 report line over one window, in one pass.

    ``now`` is injectable for the same reason ``proof.sweep_unapproved`` takes it: "seven days
    stale" and "today" are the two facts these numbers hinge on, and a test that cannot state them
    is a test that waits a week.
    """
    moment = now or datetime.now(UTC)
    config = await _config(db)
    window = _resolve_range(
        from_date=from_date,
        to_date=to_date,
        granularity=granularity,
        config=config,
        now=moment,
    )
    start, end = _instants(window, config.zone)
    return ReportsView(
        range=window,
        period_presets=config.presets,
        currency=await resolve_currency(db),
        revenue=await _revenue(
            db, start=start, end=end, granularity=granularity, zone_name=config.zone_name
        ),
        top_products=await _top_products(db, start=start, end=end, limit=config.top_products_limit),
        method_mix=await _method_mix(db, start=start, end=end),
        abandoned=await _abandoned(
            db,
            start=start,
            end=end,
            threshold_days=config.abandoned_after_days,
            now=moment,
        ),
    )
