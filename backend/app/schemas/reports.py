"""Admin reporting contract (SPEC §11, §4, phase-7 T17).

§11's *"Reports: revenue by period, top products, method mix, average order value, abandoned
configurator sessions"* — five figures the shop has never been able to see, in one payload.

**One response, not five endpoints**, following ``admin_inventory``'s precedent: the reporting
dashboard (T18) renders all five together over a single period, and five round trips would let
the five halves of one screen describe five slightly different windows.

**Every money field is an integer minor unit (dirham), frozen.** Nothing here is recomputed from
live pricing rules — ``revenue`` sums ``Order.grand_total`` and the line figures sum
``OrderItem.line_total``, both written once at checkout (Rule 2). A report that re-priced would
disagree with what the customer actually paid, which is the one thing a revenue report may not do.

**Bilingual passthrough, never locale-resolved**, like every other admin contract: both ``*_ar``
and ``*_en`` travel, because the screen renders in whichever locale the staff member is reading.

**No identity field exists in this file, and that is a rule rather than an omission**
(`docs/decisions/phase-7-decisions.md` D2): customer PII — name, phone, email, delivery address —
is never exposed on a reporting surface. A report answers *what sold*, not *who bought it*. D2 was
written for exactly this surface while it was still unbuilt, and ``test_reports`` asserts it
against the serialised response rather than trusting a reading of these classes.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.pricing import CurrencyOut

#: How the revenue series is bucketed. Structural — three calendar grains, not shop data.
ReportGranularity = Literal["day", "week", "month"]

#: What a top-products row counts. A catalogue product (standard or §9 upload) or a configured
#: stole pair; the two are ranked in one list because the shop sells both and a "top products"
#: report that showed only the catalogue would omit the core business.
TopSellerKind = Literal["product", "stole"]


class ReportRangeOut(BaseModel):
    """The window actually reported on, echoed back so the screen states its own period.

    ``timezone`` is named because the answer depends on it: ``from``/``to`` are **calendar dates
    in that zone**, not UTC instants, so a sale at 00:30 local belongs to the local day the shop
    would file it under. Echoing it makes the boundary auditable instead of implicit.
    """

    model_config = ConfigDict(from_attributes=True)

    from_date: date
    to_date: date
    granularity: ReportGranularity
    timezone: str


class RevenueBucketOut(BaseModel):
    """One period of the revenue series: its first day, what came in, and how many orders."""

    model_config = ConfigDict(from_attributes=True)

    start: date
    revenue: int
    orders: int


class RevenueOut(BaseModel):
    """§11's *"revenue by period"* and *"average order value"* — one series and its totals.

    ``average_order_value`` is ``total / order_count`` rounded **once**, banker's-style (§4), and
    is ``0`` for a period with no orders rather than an error or a null: a dashboard tile showing
    zero is honest about an empty month, and there is no division to guard at the view layer.
    """

    model_config = ConfigDict(from_attributes=True)

    buckets: list[RevenueBucketOut]
    total: int
    order_count: int
    average_order_value: int


class TopSellerOut(BaseModel):
    """One row of §11's *"top products"*, by both money and units.

    Both measures ride along because they answer different questions and routinely disagree — a
    cheap high-volume product outranks an expensive rare one on units and loses on revenue — and
    T18 charts whichever the shop asked for without a second request.

    ``id`` is the frozen ``product_id`` or ``stole_base_id``; ``kind`` says which. The names are
    the ones **frozen into the order snapshot**, so a product renamed since is reported under the
    name it was sold as (Rule 2/3).

    ``style_name_*`` is the one live-read field on this class, and only ever a *label*: the frozen
    design-line snapshot carries a stole's colour but not its cut, so three pairs of the same
    colour in different styles would otherwise all render as "Navy". Nulls when the pair has since
    been removed — the label degrades, the figures do not.
    """

    model_config = ConfigDict(from_attributes=True)

    kind: TopSellerKind
    id: int
    name_ar: str
    name_en: str
    style_name_ar: str | None = None
    style_name_en: str | None = None
    revenue: int
    units: int


class MethodMixOut(BaseModel):
    """One print method's share of §11's *"method mix"*, by money and by units.

    ``method`` is the frozen ``PrintMethod`` value read off the line's own snapshot — the same
    expression the §11 order queue filters on, so the report and the queue cannot disagree about
    what counts as a vinyl job. Lines with no print method (catalogue and §9 upload orders) are
    not in this mix: they are not pressed, and inventing a third bucket for them would make the
    two real shares unreadable.
    """

    model_config = ConfigDict(from_attributes=True)

    method: str
    revenue: int
    units: int


class AbandonedStoleOut(BaseModel):
    """Abandoned designs grouped by the stole pair they were being built on.

    The actionable half of §11's abandoned-session line: *what were they trying to make when they
    gave up*. Read live off ``StoleBase`` — an abandoned design was never sold, so there is no
    snapshot to be faithful to, and the current name is the one the shop would recognise.
    """

    model_config = ConfigDict(from_attributes=True)

    stole_base_id: int
    name_ar: str
    name_en: str
    style_name_ar: str
    style_name_en: str
    count: int


class AbandonedMethodOut(BaseModel):
    """Abandoned designs grouped by the print method they were configured for."""

    model_config = ConfigDict(from_attributes=True)

    method: str
    count: int


class AbandonedOut(BaseModel):
    """§11's *"abandoned configurator sessions"* (Q8).

    A design saved in the period, never carted, never ordered, and untouched for longer than
    ``threshold_days``. The threshold rides along so the screen can state what "abandoned"
    currently means without a second round trip — the same reason ``InventoryOut`` carries its
    low-stock levels.
    """

    model_config = ConfigDict(from_attributes=True)

    count: int
    threshold_days: int
    by_stole: list[AbandonedStoleOut]
    by_method: list[AbandonedMethodOut]


class ReportsOut(BaseModel):
    """The whole §11 reporting dashboard in one response.

    ``period_presets`` is the list of day-counts the period selector offers, served from a
    ``Setting`` row rather than written into TypeScript beside a Python tuple (Rule 4 — the same
    drift the §9 accepted-type list exists to prevent).
    """

    model_config = ConfigDict(from_attributes=True)

    range: ReportRangeOut
    period_presets: list[int]
    currency: CurrencyOut
    revenue: RevenueOut
    top_products: list[TopSellerOut]
    method_mix: list[MethodMixOut]
    abandoned: AbandonedOut
