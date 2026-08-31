"""The §7 class-roster routes — create a set, fill its table, read its verdicts (SPEC §7, §13).

Session-scoped exactly like ``/designs``, because a set *is* a design's roster: it belongs to a
registered user or a guest session, the router is CSRF-guarded, and a set this session does not own
answers the same generic ``404`` as a missing one (anti-enumeration, matching designs and assets).
The business logic lives in ``services/personalization``; this layer resolves the owner, bounds the
upload, rate-limits (§13.4) and maps domain refusals to machine ``{"code": …}`` keys.

**Two ways in, one way through** (§7 item 2). A representative types the names into a table or
uploads what their phone's spreadsheet app exported; both commit through ``PUT /rows``, so there is
exactly one place where a row becomes a stored row and exactly one set of rules it passes.
``POST /import`` only *reads* the file — it parses, measures and hands back the table for review,
and nothing about the set has changed when the response is written (phase-6 Q16).

**The verdicts are the product here** (§7 item 3). Every read of the table re-measures it through
harfbuzz against the master's panel geometry, so "this name will not fit" is the server's answer
and never the table UI's (Rule 3). That costs one scene build per request and a shaping advance per
row (T3's measured budget), which is why the two measuring routes are rate-limited alongside the
writes and the cheap ``GET /{set_id}`` is not.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_session_required, get_redis_client, require_csrf
from app.core.config import settings
from app.core.ratelimit import RateLimiter
from app.core.session import SessionData
from app.core.tabular import TableRejected
from app.db.session import get_session
from app.models.design import Design
from app.models.personalization import EntrySource, PersonalizationEntry, PersonalizationSet
from app.schemas.personalization import (
    ImportPreviewOut,
    PersonalizationRowOut,
    PersonalizationRowsOut,
    PersonalizationSetCreateRequest,
    PersonalizationSetOut,
    RowIssueOut,
    RowsReplaceRequest,
)
from app.services import design_validation
from app.services import personalization as personalization_service
from app.services.design import DesignOwner
from app.services.personalization import SetRows

router = APIRouter(
    prefix="/personalization-sets",
    tags=["personalization"],
    dependencies=[Depends(require_csrf)],
)

# The HTTP status each domain refusal maps to. The service owns *what* is wrong; the router owns
# only how that reads over the wire.
_ERROR_STATUS = {
    personalization_service.SET_NOT_FOUND: status.HTTP_404_NOT_FOUND,
}
# Everything else — including `personalization.set_in_cart`, the refusal to empty a table a
# cart line is sold against (T7) — is a 422: the request is well-formed and the rules say no.

# Import refusals that are about *size* rather than about content — the one family that is not a
# 422, because "too big" is exactly what 413 means and a client can act on the difference.
_IMPORT_TOO_LARGE = "too_large"


async def get_set_owner(
    request: Request,
    session: SessionData = Depends(get_current_session_required),
) -> DesignOwner:
    """Resolve the roster's owner: a registered ``user_id`` or the guest ``session_id``.

    A set reuses the **design** owner type deliberately: it is created from a design the same owner
    owns, and a second identical dataclass would only need converting back at every call.
    """
    if session.user_id is not None and not session.is_guest:
        return DesignOwner(user_id=uuid.UUID(session.user_id), session_id=None)
    return DesignOwner(user_id=None, session_id=request.cookies.get(settings.session_cookie_name))


async def _enforce_rate_limit(request: Request, redis: Redis) -> None:
    """Fixed-window rate limit by client IP (§13.4).

    Covers the writes **and** the two measuring reads: a verdict pass shapes every name in the
    table, so ``GET /rows`` is not the cheap read its method suggests.
    """
    client_ip = request.client.host if request.client else "unknown"
    limiter = RateLimiter(redis)
    allowed = await limiter.hit(
        f"ratelimit:personalization:{client_ip}",
        limit=settings.personalization_rate_limit_max,
        window_seconds=settings.personalization_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": personalization_service.RATE_LIMITED},
        )


def _http_error(exc: personalization_service.PersonalizationError) -> HTTPException:
    return HTTPException(
        status_code=_ERROR_STATUS.get(exc.code, status.HTTP_422_UNPROCESSABLE_CONTENT),
        detail={"code": exc.code},
    )


def _import_error(exc: TableRejected) -> HTTPException:
    """A parser refusal, namespaced and located (§13.1).

    ``row`` and ``column`` ride along when the cause has them, because "row 34, column ``name``"
    is what lets the representative fix the file; a bare "invalid file" would send them back to
    the shop.
    """
    detail: dict[str, object] = {"code": f"{personalization_service.IMPORT_CODE_PREFIX}{exc.code}"}
    if exc.row is not None:
        detail["row"] = exc.row
    if exc.column is not None:
        detail["column"] = exc.column
    return HTTPException(
        status_code=(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
            if exc.code == _IMPORT_TOO_LARGE
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        ),
        detail=detail,
    )


def _set_out(
    personalization_set: PersonalizationSet, master: Design, *, row_count: int
) -> PersonalizationSetOut:
    return PersonalizationSetOut(
        id=personalization_set.id,
        master_design_id=personalization_set.master_design_id,
        share_token=personalization_set.share_token,
        entries_open=personalization_set.entries_open,
        fields=personalization_service.fields_in(master.canvas_json),
        row_count=row_count,
        created_at=personalization_set.created_at,
        updated_at=personalization_set.updated_at,
    )


def _row_out(
    table: SetRows, index: int, entry: PersonalizationEntry | None = None
) -> PersonalizationRowOut:
    """One row + its verdict; ``entry`` is absent for an un-committed import preview."""
    verdict = table.verdicts[index]
    return PersonalizationRowOut(
        row_index=entry.row_index if entry is not None else index,
        values=table.rows[index],
        source=entry.source.value if entry is not None else None,
        status=verdict.status,
        blocks_checkout=verdict.blocks_checkout,
        issues=[
            RowIssueOut(
                code=issue.code,
                severity=issue.severity,
                field=issue.field,
                object_index=issue.object_index,
                characters=list(issue.characters),
                fitted_size_mm=issue.fitted_size_mm,
                required_size_mm=issue.required_size_mm,
            )
            for issue in verdict.issues
        ],
        fitted_sizes=dict(verdict.fitted_sizes),
        design_id=entry.design_id if entry is not None else None,
    )


def _rows_out(
    set_id: uuid.UUID, table: SetRows, entries: list[PersonalizationEntry]
) -> PersonalizationRowsOut:
    return PersonalizationRowsOut(
        set_id=set_id,
        fields=list(table.fields),
        rows=[_row_out(table, index, entry) for index, entry in enumerate(entries)],
        row_count=len(entries),
        flagged_count=table.flagged_count,
        blocks_checkout=table.blocks_checkout,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_set(
    payload: PersonalizationSetCreateRequest,
    request: Request,
    owner: DesignOwner = Depends(get_set_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> PersonalizationSetOut:
    """Open a roster against a master design this session owns (§7 item 1)."""
    await _enforce_rate_limit(request, redis)
    try:
        personalization_set, master = await personalization_service.create_set(
            db, owner, master_design_id=payload.master_design_id
        )
    except personalization_service.PersonalizationError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    return _set_out(personalization_set, master, row_count=0)


@router.get("/{set_id}")
async def get_set(
    set_id: uuid.UUID,
    owner: DesignOwner = Depends(get_set_owner),
    db: AsyncSession = Depends(get_session),
) -> PersonalizationSetOut:
    """The roster's own facts — its master, its class link, its size. No verdicts, no measuring."""
    try:
        personalization_set, master = await personalization_service.get_set(db, owner, set_id)
        entries = await personalization_service.entries_of(db, set_id)
    except personalization_service.PersonalizationError as exc:
        raise _http_error(exc) from exc
    return _set_out(personalization_set, master, row_count=len(entries))


@router.put("/{set_id}/rows")
async def replace_rows(
    set_id: uuid.UUID,
    payload: RowsReplaceRequest,
    request: Request,
    owner: DesignOwner = Depends(get_set_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> PersonalizationRowsOut:
    """Replace the whole table and answer with its verdicts (§7 items 2/3).

    Measured **after** the write and returned in the same response, because the representative's
    next question is always "which of these are wrong" and a second round-trip to find out would
    re-measure the same table anyway.
    """
    await _enforce_rate_limit(request, redis)
    try:
        _, master, entries = await personalization_service.replace_rows(
            db,
            owner,
            set_id,
            rows=[row.values for row in payload.rows],
            source=EntrySource(payload.source),
        )
        table = await personalization_service.verdicts_for(
            db, master, [entry.field_values for entry in entries], owner=owner
        )
    except personalization_service.PersonalizationError as exc:
        raise _http_error(exc) from exc
    except design_validation.DesignValidationError as exc:
        # The master itself no longer resolves — a font retired, a stole deactivated. The rows are
        # fine; the design they would be printed from is not, so it keeps its own `design.*` code.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": exc.code}
        ) from exc
    await db.commit()
    return _rows_out(set_id, table, entries)


@router.get("/{set_id}/rows")
async def get_rows(
    set_id: uuid.UUID,
    request: Request,
    owner: DesignOwner = Depends(get_set_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> PersonalizationRowsOut:
    """The stored table, re-measured (§7 item 3).

    Re-measured on every read rather than cached with the row: the verdict depends on the master's
    geometry and on ``configurator.min_text_height_mm``, both of which the shop can change after
    the row was typed — a stored verdict would be a promise about a stole nobody can keep.
    """
    await _enforce_rate_limit(request, redis)
    try:
        _, master = await personalization_service.get_set(db, owner, set_id)
        entries = await personalization_service.entries_of(db, set_id)
        table = await personalization_service.verdicts_for(
            db, master, [entry.field_values for entry in entries], owner=owner
        )
    except personalization_service.PersonalizationError as exc:
        raise _http_error(exc) from exc
    except design_validation.DesignValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": exc.code}
        ) from exc
    return _rows_out(set_id, table, entries)


@router.post("/{set_id}/import")
async def import_rows(
    set_id: uuid.UUID,
    file: UploadFile,
    request: Request,
    owner: DesignOwner = Depends(get_set_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> ImportPreviewOut:
    """Parse an uploaded class list and hand it back for review — **nothing is committed**.

    The format is decided by the file's leading bytes and never by its name or declared type
    (§13.6): a ``.csv`` whose bytes are a workbook is read as XLSX. The rows come back measured, so
    the representative sees the warnings before choosing to commit them with ``PUT /rows``
    (phase-6 Q16).
    """
    await _enforce_rate_limit(request, redis)
    try:
        _, master = await personalization_service.get_set(db, owner, set_id)
    except personalization_service.PersonalizationError as exc:
        raise _http_error(exc) from exc

    cap = await personalization_service.max_import_bytes(db)
    # Read one byte past the cap: enough to know it was exceeded, without buffering the rest
    # (the /assets upload takes the same shape).
    data = await file.read(cap + 1)
    try:
        parsed = await personalization_service.parse_import(db, master, data, max_bytes=cap)
        table = await personalization_service.verdicts_for(db, master, parsed.rows, owner=owner)
    except TableRejected as exc:
        raise _import_error(exc) from exc
    except design_validation.DesignValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": exc.code}
        ) from exc

    return ImportPreviewOut(
        source_format=parsed.source_format,
        fields=list(table.fields),
        rows=[_row_out(table, index) for index in range(len(table.rows))],
        row_count=len(table.rows),
        flagged_count=table.flagged_count,
        blocks_checkout=table.blocks_checkout,
    )
