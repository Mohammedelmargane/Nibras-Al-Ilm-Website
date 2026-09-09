"""§11 reporting aggregation and its admin route (SPEC §11, §4, phase-7 T17).

Every figure §11 asks for — *"revenue by period, top products, method mix, average order value,
abandoned configurator sessions"* — against a seeded fixture set with a **hand-computed** expected
value written literally in the test. The point is that the number is checked against arithmetic
done on paper, not against the same expression the service uses: a report whose test re-derives its
answer from the code proves only that the code is self-consistent.

Most of these build order rows directly rather than checking out over HTTP. That is deliberate and
narrow: the arithmetic tests need exact totals, exact timestamps (the timezone boundary is a
half-hour after midnight) and payment states a happy-path checkout will not produce. The one thing
direct construction cannot prove — that the aggregation reads what checkout *actually* froze — is
proved by :func:`test_the_report_reads_what_checkout_actually_froze`, which places a real order
through the T8 path and finds its own totals in the report.

Two invariants here are guarantees rather than behaviour, and both are asserted against the
serialised response rather than by reading the schema:

* **D2** — no report carries a customer name, phone, email or address, for any role.
* **The D2 pin** — production-file downloads and the production ZIP stay ``admin |
  production_staff``. A new role-guarded admin router is exactly the change most likely to disturb
  that, so it is checked here rather than assumed.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core.config import settings
from app.core.security import hash_password
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.catalogue import Category, Product, ProductType
from app.models.configurator import PrintMethod, StoleBase
from app.models.design import Design
from app.models.order import (
    Order,
    OrderItem,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
)
from app.models.personalization import EntrySource, PersonalizationEntry, PersonalizationSet
from app.models.setting import Setting
from app.models.user import User, UserRole
from app.services import reports as service
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, uniform_style
from tests.test_checkout import _add_navy, _checkout_body, _guest, _seed

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name

# The reporting zone the platform defaults to when no `reports.timezone` row is seeded — UTC+2,
# no DST, so a local day starts at 22:00 UTC the evening before. Every date below is stated in it.
_TRIPOLI_OFFSET = timedelta(hours=2)

# A fixed window well clear of "today", so nothing here depends on when the suite is run.
_FROM = date(2026, 6, 1)
_TO = date(2026, 6, 30)
# Far enough past the window that everything inside it is comfortably stale for the 7-day default.
_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)


def _local(day: date, hour: int = 12, minute: int = 0) -> datetime:
    """A UTC instant that reads as ``hour:minute`` on ``day`` in the reporting zone."""
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC) - _TRIPOLI_OFFSET


_ORDER_SEQ = iter(range(1, 9999))


async def _order(
    db: AsyncSession,
    *,
    at: datetime,
    grand_total: int,
    payment_status: PaymentStatus = PaymentStatus.paid,
    lines: list[dict] | None = None,
) -> Order:
    """One placed order, frozen in the shape ``services/checkout`` freezes (§3).

    ``lines`` are raw ``OrderItem`` kwargs so a test can state exactly what was bought and for how
    much; ``grand_total`` is independent of them on purpose, because it is the column revenue is
    summed from and the line totals are the columns the mix is summed from — conflating the two in
    the fixture would hide a report that read the wrong one.
    """
    order = Order(
        order_number=f"NB-2026-{next(_ORDER_SEQ):04d}",
        customer_name="سيف الأطرش",
        customer_email="buyer@example.com",
        customer_phone="0918887766",
        language="ar",
        shipping_address={"line1": "شارع النصر", "city": "Tripoli", "region": "Tripoli"},
        status=OrderStatus.completed,
        payment_method=PaymentMethod.cash_on_delivery,
        payment_status=payment_status,
        subtotal=grand_total,
        shipping_total=0,
        tax=0,
        discount=0,
        grand_total=grand_total,
        created_at=at,
        updated_at=at,
    )
    db.add(order)
    await db.flush()
    for line in lines or []:
        db.add(
            OrderItem(
                order_id=order.id,
                product_snapshot=line.get("product_snapshot", {}),
                design_json=line.get("design_json"),
                design_id=line.get("design_id"),
                price_breakdown={},
                quantity=line["quantity"],
                unit_price=line["line_total"] // line["quantity"],
                line_total=line["line_total"],
            )
        )
    await db.flush()
    return order


async def _stole(db: AsyncSession, *, colour_name: str, style_code: str) -> StoleBase:
    """One purchasable pair — a colour cut in a style (§5.1)."""
    style = uniform_style(style_code, panel_count=1)
    fabric = colour(colour_name, hex_=f"#{abs(hash(colour_name)) % 0xFFFFFF:06x}")
    db.add_all([style, fabric])
    await db.flush()
    stole = StoleBase(
        stole_colour_id=fabric.id,
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=10,
        is_active=True,
    )
    db.add(stole)
    await db.flush()
    # `name_ar`/`hex` are properties reading through `colour`, and a freshly-added row has no
    # relationship loaded — accessing one would lazy-load inside the async context.
    await db.refresh(stole, ["colour", "style"])
    return stole


def _stole_line(stole: StoleBase, *, method: str, quantity: int, line_total: int) -> dict:
    """A configured-stole line, frozen with the keys ``services/checkout`` writes."""
    return {
        "design_id": uuid.uuid4(),
        "product_snapshot": {
            "type": "configured_stole",
            "stole_base_id": stole.id,
            "stole_name_ar": stole.name_ar,
            "stole_name_en": stole.name_en,
            "hex": stole.hex,
            "method": method,
        },
        "design_json": {"canvas_json": {}, "stole_base_id": stole.id, "method": method},
        "quantity": quantity,
        "line_total": line_total,
    }


def _product_line(product: Product, *, quantity: int, line_total: int) -> dict:
    """A catalogue line, frozen with the keys ``services/checkout`` writes."""
    return {
        "product_snapshot": {
            "product_id": product.id,
            "slug": product.slug,
            "name_ar": product.name_ar,
            "name_en": product.name_en,
            "type": product.type.value,
            "variant_sku": f"{product.slug}-1",
        },
        "quantity": quantity,
        "line_total": line_total,
    }


async def _product(db: AsyncSession, *, slug: str, name_en: str) -> Product:
    category = await db.scalar(select(Category).where(Category.slug == "reports"))
    if category is None:
        category = Category(slug="reports", name_ar="تقارير", name_en="Reports", sort_order=0)
        db.add(category)
        await db.flush()
    product = Product(
        category_id=category.id,
        slug=slug,
        name_ar=name_en,
        name_en=name_en,
        type=ProductType.standard,
        base_price=50_000,
        is_active=True,
    )
    db.add(product)
    await db.flush()
    return product


async def _design(
    db: AsyncSession,
    stole: StoleBase,
    *,
    touched: datetime,
    method: PrintMethod = PrintMethod.vinyl,
) -> Design:
    """A saved design whose last activity was ``touched``."""
    design = Design(
        session_id="guest-session",
        stole_base_id=stole.id,
        method=method,
        canvas_json={},
        share_token=uuid.uuid4().hex,
        created_at=touched,
        updated_at=touched,
    )
    db.add(design)
    await db.flush()
    return design


async def _view(db: AsyncSession, **kwargs) -> service.ReportsView:
    """The default window used by nearly every test here."""
    params = {"from_date": _FROM, "to_date": _TO, "now": _NOW, **kwargs}
    return await service.reports_view(db, **params)


# --- Revenue by period, and average order value (§11, §4) ---------------------------------------


async def test_revenue_buckets_the_frozen_order_totals_by_local_day(db_session):
    """Three paid orders on two days: 120_000 + 80_000 on the 3rd, 50_000 on the 5th."""
    await _order(db_session, at=_local(date(2026, 6, 3), 9), grand_total=120_000)
    await _order(db_session, at=_local(date(2026, 6, 3), 17), grand_total=80_000)
    await _order(db_session, at=_local(date(2026, 6, 5), 11), grand_total=50_000)

    revenue = (await _view(db_session)).revenue

    assert [(b.start, b.revenue, b.orders) for b in revenue.buckets] == [
        (date(2026, 6, 3), 200_000, 2),
        (date(2026, 6, 5), 50_000, 1),
    ]
    assert revenue.total == 250_000
    assert revenue.order_count == 3


async def test_only_paid_orders_are_revenue(db_session):
    """Rule: money actually taken. A refund stamps ``refunded`` and leaves on its own."""
    await _order(db_session, at=_local(date(2026, 6, 10)), grand_total=100_000)
    await _order(
        db_session,
        at=_local(date(2026, 6, 10)),
        grand_total=999_000,
        payment_status=PaymentStatus.awaiting_verification,
    )
    await _order(
        db_session,
        at=_local(date(2026, 6, 11)),
        grand_total=777_000,
        payment_status=PaymentStatus.refunded,
    )
    await _order(
        db_session,
        at=_local(date(2026, 6, 11)),
        grand_total=555_000,
        payment_status=PaymentStatus.pending,
    )

    revenue = (await _view(db_session)).revenue

    assert revenue.total == 100_000
    assert revenue.order_count == 1


async def test_orders_outside_the_window_are_not_counted(db_session):
    """Both bounds are inclusive calendar dates: the first and last days count whole."""
    await _order(db_session, at=_local(date(2026, 5, 31), 23), grand_total=1_000)
    await _order(db_session, at=_local(date(2026, 6, 1), 0, 5), grand_total=10_000)
    await _order(db_session, at=_local(date(2026, 6, 30), 23, 55), grand_total=20_000)
    await _order(db_session, at=_local(date(2026, 7, 1), 0, 30), grand_total=2_000)

    revenue = (await _view(db_session)).revenue

    assert revenue.total == 30_000
    assert revenue.order_count == 2


async def test_a_sale_just_after_local_midnight_lands_on_the_local_day(db_session):
    """The reason the reporting zone exists.

    00:30 on 4 June in Tripoli is 22:30 on 3 June UTC. Bucketed in UTC this sale would be filed
    under the 3rd — a day the shop was already told had closed at 200_000.
    """
    at = datetime(2026, 6, 3, 22, 30, tzinfo=UTC)
    assert at.astimezone(UTC).date() == date(2026, 6, 3)  # …and yet it is the 4th in Tripoli.
    await _order(db_session, at=at, grand_total=64_000)

    revenue = (await _view(db_session)).revenue

    assert [(b.start, b.revenue) for b in revenue.buckets] == [(date(2026, 6, 4), 64_000)]


async def test_average_order_value_rounds_once_banker_style(db_session):
    """Three orders totalling 100_001 → 33333.66… → 33_334 (§4: round once, at the end)."""
    await _order(db_session, at=_local(date(2026, 6, 2)), grand_total=33_334)
    await _order(db_session, at=_local(date(2026, 6, 3)), grand_total=33_334)
    await _order(db_session, at=_local(date(2026, 6, 4)), grand_total=33_333)

    revenue = (await _view(db_session)).revenue

    assert revenue.total == 100_001
    assert revenue.average_order_value == 33_334


async def test_average_order_value_is_zero_on_an_empty_period(db_session):
    """A tile reading zero is honest about a month with no orders; a 500 is not."""
    revenue = (await _view(db_session)).revenue

    assert (revenue.buckets, revenue.total, revenue.order_count) == ([], 0, 0)
    assert revenue.average_order_value == 0


async def test_month_granularity_collapses_the_window_to_one_bucket(db_session):
    await _order(db_session, at=_local(date(2026, 6, 3)), grand_total=10_000)
    await _order(db_session, at=_local(date(2026, 6, 25)), grand_total=15_000)

    revenue = (await _view(db_session, granularity="month")).revenue

    assert [(b.start, b.revenue, b.orders) for b in revenue.buckets] == [
        (date(2026, 6, 1), 25_000, 2)
    ]


# --- Top products (§11) -------------------------------------------------------------------------


async def test_top_products_ranks_catalogue_products_and_stoles_in_one_list(db_session):
    """§11's "top products" over both things the shop sells, by money **and** by units.

    Hand-computed: the mug sells 12 units for 60_000; the stole sells 3 for 360_000. The stole
    outranks it on revenue and loses on units, which is the disagreement both measures exist for.
    """
    mug = await _product(db_session, slug="mug", name_en="Mug")
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    await _order(
        db_session,
        at=_local(date(2026, 6, 4)),
        grand_total=420_000,
        lines=[
            _product_line(mug, quantity=5, line_total=25_000),
            _stole_line(stole, method="vinyl", quantity=3, line_total=360_000),
        ],
    )
    await _order(
        db_session,
        at=_local(date(2026, 6, 9)),
        grand_total=35_000,
        lines=[_product_line(mug, quantity=7, line_total=35_000)],
    )

    top = (await _view(db_session)).top_products

    assert [(t.kind, t.name_en, t.revenue, t.units) for t in top] == [
        ("stole", "Navy", 360_000, 3),
        ("product", "Mug", 60_000, 12),
    ]


async def test_an_unpaid_order_is_absent_from_top_products(db_session):
    mug = await _product(db_session, slug="mug", name_en="Mug")
    await _order(
        db_session,
        at=_local(date(2026, 6, 4)),
        grand_total=25_000,
        payment_status=PaymentStatus.awaiting_verification,
        lines=[_product_line(mug, quantity=5, line_total=25_000)],
    )

    assert (await _view(db_session)).top_products == []


async def test_two_pairs_of_the_same_colour_are_told_apart_by_their_cut(db_session):
    """The reason the style label is looked up live.

    The frozen design-line snapshot records the colour and not the cut, so without the lookup both
    rows read "Navy" and the shop cannot tell which of its two cuts is selling.
    """
    band = await _stole(db_session, colour_name="Navy", style_code="BAND")
    yoke = await _stole(db_session, colour_name="Navy", style_code="YOKE")
    await _order(
        db_session,
        at=_local(date(2026, 6, 6)),
        grand_total=300_000,
        lines=[
            _stole_line(band, method="vinyl", quantity=1, line_total=100_000),
            _stole_line(yoke, method="vinyl", quantity=1, line_total=200_000),
        ],
    )

    top = (await _view(db_session)).top_products

    assert [t.name_en for t in top] == ["Navy", "Navy"]
    assert [t.style_name_en for t in top] == ["YOKE", "BAND"]
    assert [t.revenue for t in top] == [200_000, 100_000]


async def test_a_renamed_product_stays_one_row_under_its_current_name(db_session):
    """Grouping is on the frozen id, so a rename mid-period cannot split one product in two.

    Two lines frozen under two different names sum to one row of 3 units — and the row is labelled
    with the name the shop uses now, which is the one a person reading the dashboard recognises.
    """
    mug = await _product(db_session, slug="mug", name_en="Mug")
    old = _product_line(mug, quantity=1, line_total=10_000)
    old["product_snapshot"] = {**old["product_snapshot"], "name_en": "Old Mug", "name_ar": "قديم"}
    await _order(db_session, at=_local(date(2026, 6, 4)), grand_total=10_000, lines=[old])
    mug.name_en = "New Mug"
    await db_session.flush()
    await _order(
        db_session,
        at=_local(date(2026, 6, 8)),
        grand_total=20_000,
        lines=[_product_line(mug, quantity=2, line_total=20_000)],
    )

    top = (await _view(db_session)).top_products

    assert [(t.id, t.name_en, t.revenue, t.units) for t in top] == [(mug.id, "New Mug", 30_000, 3)]


async def test_a_deleted_product_is_reported_under_its_frozen_name(db_session):
    """``OrderItem`` carries no FK to the catalogue by design — an order outlives what it points
    at (``models/order``). So a hard-deleted product is ordinary here, and the frozen snapshot is
    what is left to name it by."""
    mug = await _product(db_session, slug="mug", name_en="Mug")
    await _order(
        db_session,
        at=_local(date(2026, 6, 4)),
        grand_total=25_000,
        lines=[_product_line(mug, quantity=5, line_total=25_000)],
    )
    await db_session.delete(mug)
    await db_session.flush()

    top = (await _view(db_session)).top_products

    assert [(t.name_en, t.revenue, t.units) for t in top] == [("Mug", 25_000, 5)]


async def test_top_products_honours_the_limit_setting(db_session):
    """Rule 4: how many rows "top" means is the shop's answer, not a constant."""
    db_session.add(Setting(key=service.TOP_PRODUCTS_LIMIT_SETTING, value="2"))
    for index in range(4):
        product = await _product(db_session, slug=f"p{index}", name_en=f"P{index}")
        await _order(
            db_session,
            at=_local(date(2026, 6, 4)),
            grand_total=(index + 1) * 1_000,
            lines=[_product_line(product, quantity=1, line_total=(index + 1) * 1_000)],
        )

    top = (await _view(db_session)).top_products

    assert [t.name_en for t in top] == ["P3", "P2"]


# --- Method mix (§11) ---------------------------------------------------------------------------


async def test_method_mix_splits_the_two_press_methods(db_session):
    """Hand-computed: vinyl 100_000 over 1 unit plus 60_000 over 2; sublimation 90_000 over 3."""
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    mug = await _product(db_session, slug="mug", name_en="Mug")
    await _order(
        db_session,
        at=_local(date(2026, 6, 4)),
        grand_total=250_000,
        lines=[
            _stole_line(stole, method="vinyl", quantity=1, line_total=100_000),
            _stole_line(stole, method="sublimation", quantity=3, line_total=90_000),
            # Not pressed, so not in a press-method mix.
            _product_line(mug, quantity=5, line_total=25_000),
        ],
    )
    await _order(
        db_session,
        at=_local(date(2026, 6, 12)),
        grand_total=60_000,
        lines=[_stole_line(stole, method="vinyl", quantity=2, line_total=60_000)],
    )

    mix = (await _view(db_session)).method_mix

    assert [(m.method, m.revenue, m.units) for m in mix] == [
        ("sublimation", 90_000, 3),
        ("vinyl", 160_000, 3),
    ]


async def test_an_order_with_no_configured_line_has_no_method_mix(db_session):
    mug = await _product(db_session, slug="mug", name_en="Mug")
    await _order(
        db_session,
        at=_local(date(2026, 6, 4)),
        grand_total=25_000,
        lines=[_product_line(mug, quantity=5, line_total=25_000)],
    )

    assert (await _view(db_session)).method_mix == []


# --- Abandoned configurator sessions (§11, Q8) --------------------------------------------------


async def test_a_stale_unreferenced_design_is_an_abandoned_session(db_session):
    """Q8: saved, never carted, never ordered, and untouched for longer than the threshold."""
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    await _design(db_session, stole, touched=_local(date(2026, 6, 4)))
    await _design(db_session, stole, touched=_local(date(2026, 6, 5)), method=PrintMethod.vinyl)
    await _design(
        db_session, stole, touched=_local(date(2026, 6, 6)), method=PrintMethod.sublimation
    )

    abandoned = (await _view(db_session)).abandoned

    assert abandoned.count == 3
    assert abandoned.threshold_days == service.DEFAULT_ABANDONED_AFTER_DAYS
    assert [(s.name_en, s.style_name_en, s.count) for s in abandoned.by_stole] == [
        ("Navy", "BAND", 3)
    ]
    assert [(m.method, m.count) for m in abandoned.by_method] == [("vinyl", 2), ("sublimation", 1)]


async def test_a_design_touched_inside_the_threshold_is_not_yet_abandoned(db_session):
    """Somebody who saved a design yesterday has not given up on it."""
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    recent = _NOW - timedelta(days=2)
    await _design(db_session, stole, touched=recent)

    view = await service.reports_view(db_session, from_date=_FROM, to_date=recent.date(), now=_NOW)

    assert view.abandoned.count == 0


async def test_a_carted_or_ordered_design_is_never_abandoned(db_session):
    """It did not end in abandonment — it ended in a cart, or in a sale."""
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    ordered = await _design(db_session, stole, touched=_local(date(2026, 6, 4)))
    await _order(
        db_session,
        at=_local(date(2026, 6, 4)),
        grand_total=100_000,
        lines=[
            {
                **_stole_line(stole, method="vinyl", quantity=1, line_total=100_000),
                "design_id": ordered.id,
            }
        ],
    )

    assert (await _view(db_session)).abandoned.count == 0


async def test_a_class_orders_derived_units_are_not_abandoned_sessions(db_session):
    """The regression this exclusion exists for.

    ``personalization.materialise_units`` writes one real ``Design`` row per graduate, and none is
    referenced by a cart line or an order item — the roster holds them through
    ``PersonalizationEntry.design_id``. Excluding only the cart and the order would report a
    **successful** sixty-name class order as sixty abandoned sessions, and the number would grow
    with the shop's best orders.
    """
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    master = await _design(db_session, stole, touched=_local(date(2026, 6, 4)))
    roster = PersonalizationSet(
        master_design_id=master.id,
        session_id="guest-session",
        share_token=uuid.uuid4().hex,
        entries_open=False,
    )
    db_session.add(roster)
    await db_session.flush()
    for row_index in range(60):
        unit = await _design(db_session, stole, touched=_local(date(2026, 6, 4)))
        db_session.add(
            PersonalizationEntry(
                set_id=roster.id,
                row_index=row_index,
                field_values={"name": f"graduate {row_index}"},
                source=EntrySource.import_,
                design_id=unit.id,
            )
        )
    await db_session.flush()
    # The master itself was sold, so it is not abandoned either.
    await _order(
        db_session,
        at=_local(date(2026, 6, 4)),
        grand_total=100_000,
        lines=[
            {
                **_stole_line(stole, method="vinyl", quantity=60, line_total=100_000),
                "design_id": master.id,
            }
        ],
    )

    assert (await _view(db_session)).abandoned.count == 0


async def test_an_abandoned_class_master_is_counted_once(db_session):
    """The other half of the same rule: a class rep who gave up is one abandoned session, not
    sixty-one — and not zero either."""
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    master = await _design(db_session, stole, touched=_local(date(2026, 6, 4)))
    roster = PersonalizationSet(
        master_design_id=master.id,
        session_id="guest-session",
        share_token=uuid.uuid4().hex,
        entries_open=True,
    )
    db_session.add(roster)
    await db_session.flush()
    for row_index in range(3):
        unit = await _design(db_session, stole, touched=_local(date(2026, 6, 4)))
        db_session.add(
            PersonalizationEntry(
                set_id=roster.id,
                row_index=row_index,
                field_values={"name": "x"},
                source=EntrySource.inline,
                design_id=unit.id,
            )
        )
    await db_session.flush()

    assert (await _view(db_session)).abandoned.count == 1


async def test_the_abandonment_threshold_comes_from_its_setting_row(db_session):
    """Rule 4 — how long is "given up on" is the shop's answer."""
    db_session.add(Setting(key=service.ABANDONED_AFTER_SETTING, value="90"))
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    await _design(db_session, stole, touched=_local(date(2026, 6, 4)))

    view = await _view(db_session)

    # 4 June is 41 days before _NOW — stale at 7 days, not yet at 90.
    assert view.abandoned.threshold_days == 90
    assert view.abandoned.count == 0


# --- The window itself --------------------------------------------------------------------------


async def test_an_inverted_range_is_refused(db_session):
    with pytest.raises(service.RangeInvalid):
        await service.reports_view(
            db_session, from_date=date(2026, 6, 30), to_date=date(2026, 6, 1), now=_NOW
        )


async def test_a_range_wider_than_the_cap_is_refused(db_session):
    db_session.add(Setting(key=service.MAX_RANGE_SETTING, value="30"))

    with pytest.raises(service.RangeTooLong):
        await service.reports_view(
            db_session, from_date=date(2026, 6, 1), to_date=date(2026, 7, 15), now=_NOW
        )
    # Exactly at the cap is allowed — 1 to 30 June is thirty days, both ends inclusive.
    view = await service.reports_view(
        db_session, from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), now=_NOW
    )
    assert view.range.to_date == date(2026, 6, 30)


async def test_an_omitted_range_defaults_to_the_setting_window_ending_today(db_session):
    db_session.add(Setting(key=service.DEFAULT_PERIOD_SETTING, value="7"))

    view = await service.reports_view(db_session, now=_NOW)

    # _NOW is 15 July; a seven-day window ending today starts on the 9th (both ends inclusive).
    assert (view.range.from_date, view.range.to_date) == (date(2026, 7, 9), date(2026, 7, 15))
    assert view.range.timezone == service.DEFAULT_TIMEZONE


async def test_the_period_presets_come_from_their_setting_row(db_session):
    """Rule 4: one server-side source for the selector, never a TypeScript array beside it."""
    assert (await _view(db_session)).period_presets == list(service.DEFAULT_PERIOD_PRESETS)

    db_session.add(Setting(key=service.PERIOD_PRESETS_SETTING, value=" 1, 14 ,  14, oops, 60 "))
    assert (await _view(db_session)).period_presets == [1, 14, 60]


async def test_an_unresolvable_timezone_falls_back_to_utc(db_session):
    """A mistyped row must not take the dashboard down, and it must not reach Postgres either.

    The same name is handed to ``timezone()`` inside the bucket expression, so falling back only
    on the Python side would turn a typo into a 500 from the database. The response echoes the zone
    that was actually used, which is how the shop sees its row was not understood.
    """
    db_session.add(Setting(key=service.TIMEZONE_SETTING, value="Mars/Olympus_Mons"))
    await _order(db_session, at=datetime(2026, 6, 3, 22, 30, tzinfo=UTC), grand_total=64_000)

    view = await _view(db_session)

    assert view.range.timezone == "UTC"
    # In UTC the 22:30 sale is the 3rd; under Africa/Tripoli it would have been the 4th.
    assert [b.start for b in view.revenue.buckets] == [date(2026, 6, 3)]


# --- The route: roles, PII, and the frozen numbers ----------------------------------------------


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    fake_redis = fake_aioredis.FakeRedis(decode_responses=True)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _override_store() -> AsyncIterator[SessionStore]:
        yield SessionStore(fake_redis)

    async def _override_redis() -> AsyncIterator[object]:
        yield fake_redis

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_session_store] = _override_store
    app.dependency_overrides[get_redis_client] = _override_redis
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()


async def _login(
    db: AsyncSession, client: AsyncClient, *, role: UserRole = UserRole.admin
) -> dict[str, str]:
    db.add(
        User(
            email=f"{role.value}@nibras.test",
            full_name=role.value,
            phone=None,
            password_hash=hash_password("staff-pw-123"),
            role=role,
            is_active=True,
        )
    )
    await db.commit()
    resp = await client.post(
        "/auth/login", json={"email": f"{role.value}@nibras.test", "password": "staff-pw-123"}
    )
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


async def test_a_guest_cannot_read_the_reports(client):
    resp = await client.get("/admin/reports")

    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "auth.not_authenticated"


@pytest.mark.parametrize("role", [UserRole.production_staff, UserRole.customer])
async def test_only_an_admin_may_read_the_reports(client, db_session, role):
    """§11 scopes ``production_staff`` to "order queue and files only" — revenue is not a
    shop-floor concern — and D1 removed the ``viewer`` role that §11 also named."""
    await _login(db_session, client, role=role)

    resp = await client.get("/admin/reports")

    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "auth.forbidden"


async def test_an_admin_reads_the_whole_dashboard_in_one_response(client, db_session):
    await _login(db_session, client)
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    await _order(
        db_session,
        at=_local(date(2026, 6, 4)),
        grand_total=100_000,
        lines=[_stole_line(stole, method="vinyl", quantity=2, line_total=100_000)],
    )

    resp = await client.get("/admin/reports", params={"from": "2026-06-01", "to": "2026-06-30"})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["range"] == {
        "from_date": "2026-06-01",
        "to_date": "2026-06-30",
        "granularity": "day",
        "timezone": service.DEFAULT_TIMEZONE,
    }
    assert body["revenue"]["total"] == 100_000
    assert body["revenue"]["average_order_value"] == 100_000
    assert body["method_mix"] == [{"method": "vinyl", "revenue": 100_000, "units": 2}]
    assert body["period_presets"] == list(service.DEFAULT_PERIOD_PRESETS)
    assert body["currency"] == {"code": "LYD", "minor_unit_scale": 1000}


async def test_an_inverted_range_is_refused_in_words(client, db_session):
    await _login(db_session, client)

    resp = await client.get("/admin/reports", params={"from": "2026-06-30", "to": "2026-06-01"})

    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "admin.report_range_invalid"


async def test_a_range_wider_than_the_cap_is_refused_in_words(client, db_session):
    await _login(db_session, client)
    db_session.add(Setting(key=service.MAX_RANGE_SETTING, value="7"))
    await db_session.flush()

    resp = await client.get("/admin/reports", params={"from": "2026-06-01", "to": "2026-06-30"})

    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "admin.report_range_too_long"


async def test_no_report_carries_customer_pii(client, db_session):
    """D2, asserted against the bytes rather than against a reading of the schema.

    *"Customer PII (name, phone, email, delivery address) is never exposed to any non-admin
    role … it governs the shape of the T17/T18 reporting surface"* — and the surface holds the
    rule for **every** role, admin included: a report answers what sold, not who bought it.
    """
    await _login(db_session, client)
    stole = await _stole(db_session, colour_name="Navy", style_code="BAND")
    order = await _order(
        db_session,
        at=_local(date(2026, 6, 4)),
        grand_total=100_000,
        lines=[_stole_line(stole, method="vinyl", quantity=1, line_total=100_000)],
    )

    resp = await client.get("/admin/reports", params={"from": "2026-06-01", "to": "2026-06-30"})

    assert resp.status_code == 200, resp.text
    body = resp.text
    for secret in (
        order.customer_name,
        order.customer_phone,
        order.customer_email,
        order.shipping_address["line1"],
        order.order_number,
    ):
        assert secret not in body, f"{secret!r} reached a report"


async def test_the_report_reads_what_checkout_actually_froze(client, db_session):
    """The one test that goes through the real T8 path, because it is the only way to prove the
    aggregation reads the columns checkout writes rather than the ones this file writes."""
    seed = await _seed(db_session)
    headers = await _guest(client)
    await _add_navy(client, headers, seed.navy_variant_id, 10)
    placed = await client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=695_000,
        ),
        headers=headers,
    )
    assert placed.status_code == 201, placed.text
    order = await db_session.scalar(
        select(Order).where(Order.order_number == placed.json()["order_number"])
    )
    assert order is not None
    order.payment_status = PaymentStatus.paid
    await db_session.flush()
    today = order.created_at.astimezone(UTC).date()

    admin_headers = await _login(db_session, client)
    resp = await client.get(
        "/admin/reports",
        params={
            "from": (today - timedelta(days=1)).isoformat(),
            "to": (today + timedelta(days=1)).isoformat(),
        },
        headers=admin_headers,
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    # 10 stoles at the 68_000 tier = 680_000 goods + 15_000 flat shipping (test_checkout's seed).
    assert body["revenue"]["total"] == 695_000
    assert body["revenue"]["order_count"] == 1
    assert body["revenue"]["average_order_value"] == 695_000
    # The line metrics read the frozen line total, which excludes shipping.
    assert [(t["kind"], t["name_en"], t["revenue"], t["units"]) for t in body["top_products"]] == [
        ("product", "Stole", 680_000, 10)
    ]


async def test_production_downloads_still_admit_production_staff(client, db_session):
    """The D2 pin, checked rather than assumed: adding an admin-only reporting router must not
    have narrowed the routes §11 scopes to the shop floor."""
    await _login(db_session, client, role=UserRole.production_staff)

    listing = await client.get("/admin/orders/NB-2026-9999/production-files")
    archive = await client.get("/admin/orders/NB-2026-9999/production-files.zip")

    # Reachable for production_staff — it is the *order* that is missing, not the permission.
    for resp in (listing, archive):
        assert resp.status_code == 404, resp.text
        assert resp.json()["detail"]["code"] == "production.order_not_found"
