"""Admin inventory read route (SPEC §11, §13.3, phase-7 T15).

§11's *"Inventory: stole stock, vinyl roll remaining length with low-stock alerts"*, as the one
thing the dashboard could not do: read the numbers. Movement has been automatic since Phase 4
(``services/inventory`` on the ``in_production`` / ``cancelled`` transitions), but stock was only
ever visible inside the edit forms that happen to hold it — and a stole's count was not visible
anywhere at all.

**Read-only, and deliberately so.** Restocking is editing the row that carries the number, which
``api/admin/configurator`` already does; a second write path onto ``stock_qty`` and
``stock_length_mm`` is how the two of them start disagreeing. This route answers "what is left, and
what is low", and the screen links to the form that changes it.

**`admin` only.** §11 scopes ``production_staff`` to *"order queue and files only"* — the shop floor
runs jobs, it does not manage stock — so unlike ``api/admin/production`` this router names one role.
Business logic (the banding, the thresholds) lives in ``services/inventory``; this handler binds and
serialises, nothing else.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_csrf, require_role
from app.db.session import get_session
from app.models.user import UserRole
from app.schemas.admin_inventory import InventoryOut
from app.services import inventory as service

router = APIRouter(
    prefix="/admin/inventory",
    tags=["admin"],
    dependencies=[Depends(require_role(UserRole.admin)), Depends(require_csrf)],
)


@router.get("")
async def get_inventory(db: AsyncSession = Depends(get_session)) -> InventoryOut:
    """Every active stole pair and vinyl colour with what is left of it, banded against §11's
    thresholds.

    Feeds both the inventory screen and the dashboard's low-stock banner: the banner is derived
    from these ``is_low`` flags rather than stored, so restocking clears it with nothing else to
    update (Q16/D25).
    """
    return InventoryOut.model_validate(await service.inventory_view(db))
