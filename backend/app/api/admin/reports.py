"""Admin reporting read route (SPEC §11, §13.3, phase-7 T17).

§11's *"Reports: revenue by period, top products, method mix, average order value, abandoned
configurator sessions"* — the five figures the shop has never been able to see, over one window.

**Read-only, and there is nothing here to write.** A report is a view of orders and designs that
already exist; every number it shows was frozen by the checkout that produced it. Nothing on this
router mutates anything.

**`admin` only.** §11 scopes ``production_staff`` to *"order queue and files only"* — revenue is
not a shop-floor concern — and the ``viewer`` role that §11 also named was removed at the Phase-7
review (``docs/decisions/phase-7-decisions.md`` D1), so this router names the one role that exists.
Unchanged by this task, and pinned by a test in ``test_reports``: production-file downloads and the
production ZIP stay ``admin | production_staff`` (D2, "pinned alongside it").

Business logic — the window, the aggregation, the Setting rows — lives in ``services/reports``;
this handler binds query parameters, maps the two domain errors to their codes, and serialises.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_csrf, require_role
from app.db.session import get_session
from app.models.user import UserRole
from app.schemas.reports import ReportGranularity, ReportsOut
from app.services import reports as service

router = APIRouter(
    prefix="/admin/reports",
    tags=["admin"],
    dependencies=[Depends(require_role(UserRole.admin)), Depends(require_csrf)],
)

# Both refusals are about the *window the caller asked for*, so both are 400 rather than 404/409:
# nothing is missing and nothing conflicts — the request names a period that cannot be reported on
# (§13.1: a specific code, never a silently corrected range).
_ERROR_STATUS: dict[type[service.ReportError], tuple[int, str]] = {
    service.RangeInvalid: (status.HTTP_400_BAD_REQUEST, "admin.report_range_invalid"),
    service.RangeTooLong: (status.HTTP_400_BAD_REQUEST, "admin.report_range_too_long"),
}


@router.get("")
async def get_reports(
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    granularity: ReportGranularity = "day",
    db: AsyncSession = Depends(get_session),
) -> ReportsOut:
    """Every §11 report line over one period.

    ``from``/``to`` are inclusive calendar dates **in the reporting timezone** (``reports.timezone``
    — the response echoes which one), so "1 to 9 September" is nine whole days. Omit either and the
    service fills it in from ``reports.default_period_days``; omit both for the default window
    ending today.
    """
    try:
        view = await service.reports_view(
            db, from_date=from_date, to_date=to_date, granularity=granularity
        )
    except service.ReportError as exc:
        status_code, code = _ERROR_STATUS[type(exc)]
        raise HTTPException(status_code=status_code, detail={"code": code}) from exc
    return ReportsOut.model_validate(view)
