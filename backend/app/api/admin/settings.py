"""Admin settings read/write routes (SPEC §11 extension, §13.1, T29).

The surface that did not exist. `Setting` holds the operational configuration §11's screens read —
the platen ceiling, the weeding minimum, the surcharges, the bank details — and sixteen of those
rows ship at zero or blank because only the shop can know them. Until this router, **nothing in the
application wrote a `Setting`**: five gap-register entries disposed of real requirements with "the
shop sets a row", and the shop had no way to set one.

**Beyond §11, and deliberately so.** §11 lists the admin surfaces it asks for — order queue, order
detail, inventory, catalogue and configurator CRUD, reports, roles — and a settings screen is not
among them. This is a decided extension (product owner, 2026-09-12), recorded as such, not a
reading of §11.

**`admin` only.** §11 scopes ``production_staff`` to *"order queue and files only"*; these rows
include every pricing rate and the shop's bank account, so this is the narrowest role that exists —
the same posture as ``admin/reports``.

Which rows may be written is ``services/admin_settings``'s decision, not this handler's: it binds
the path, maps the three domain errors to their codes, and serialises.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_csrf, require_role
from app.db.session import get_session
from app.models.user import UserRole
from app.schemas.admin_setting import SettingListOut, SettingOut, SettingUpdateRequest
from app.services import admin_settings as service

router = APIRouter(
    prefix="/admin/settings",
    tags=["admin"],
    dependencies=[Depends(require_role(UserRole.admin)), Depends(require_csrf)],
)

# 404 for a key with no row (the key set belongs to the code, so this route never creates one);
# 403 for a row the shop may not own, because the refusal is about authority rather than the value;
# 422 for a value that does not parse as its declared kind (§13.1 — a specific code, never a
# silently corrected number).
_ERROR_STATUS: dict[type[service.AdminSettingError], tuple[int, str]] = {
    service.SettingNotFound: (status.HTTP_404_NOT_FOUND, "admin.setting_not_found"),
    service.SettingBlocked: (status.HTTP_403_FORBIDDEN, "admin.setting_blocked"),
    service.SettingInvalid: (status.HTTP_422_UNPROCESSABLE_CONTENT, "admin.setting_invalid"),
}


def _http_error(exc: service.AdminSettingError) -> HTTPException:
    code, detail = _ERROR_STATUS[type(exc)]
    # `SettingInvalid` carries why it did not parse ("not a whole number"); the reason is for the
    # log and the developer, and the customer-facing half is the code the frontend localises.
    return HTTPException(status_code=code, detail={"code": detail})


def _out(setting: service.EditableSetting) -> SettingOut:
    return SettingOut(
        key=setting.key,
        value=setting.value,
        description=setting.description,
        kind=setting.kind,
        editable=setting.editable,
    )


@router.get("")
async def list_settings(db: AsyncSession = Depends(get_session)) -> SettingListOut:
    """Every `Setting` row in key order, each with its kind and whether it may be written.

    Blocked rows are included and flagged rather than filtered out, so the screen shows the whole
    configuration and says which parts a developer owns.
    """
    return SettingListOut(settings=[_out(row) for row in await service.list_settings(db)])


@router.put("/{key}")
async def update_setting(
    key: str,
    payload: SettingUpdateRequest,
    db: AsyncSession = Depends(get_session),
) -> SettingOut:
    """Write one row, after validating the value against the key's declared kind.

    ``PUT`` rather than ``PATCH``: the row has one field the shop owns, so the request carries its
    whole editable state and is idempotent. The response is the stored row, which is the
    **normalised** value — ``" 15 "`` comes back ``"15"`` — so the screen shows what was actually
    saved rather than what was typed.
    """
    try:
        updated = await service.update_setting(db, key, payload.value)
    except service.AdminSettingError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    return _out(updated)
