"""The §7 class-roster routes — create a set, fill its table, read its verdicts (SPEC §7, §13).

**Two routers, two audiences.** ``router`` is the representative's: session-scoped exactly like
``/designs``, because a set *is* a design's roster: it belongs to a registered user or a guest
session, the router is CSRF-guarded, and a set this session does not own answers the same generic
``404`` as a missing one (anti-enumeration, matching designs and assets). ``public_router``
(Phase-6 T9, at the bottom of this module) is the **class link** — session-free, CSRF-free, opened
by the set's own share token, and holding a much narrower view of the same roster.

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
writes and the two cheap reads — ``GET /{set_id}`` and the T23 lookup by master — are not.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, status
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
    ClassEntryOut,
    ClassEntrySubmitRequest,
    ClassLinkOut,
    ImportPreviewOut,
    PersonalizationRowOut,
    PersonalizationRowsOut,
    PersonalizationSetCreateRequest,
    PersonalizationSetOut,
    RowIssueOut,
    RowsReplaceRequest,
)
from app.services import design_validation, personalization_rows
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

# The same mapping for the public class link (T9), which needs one status the owner's routes do
# not: a set that has stopped accepting names is a **409**, because the link is real, the request
# is well-formed, and what refuses it is the roster's state — the status `proof` gives an
# already-approved proof. A 422 would tell the classmate to correct something they cannot.
_CLASS_LINK_ERROR_STATUS = {
    personalization_service.SET_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    personalization_service.ENTRIES_CLOSED: status.HTTP_409_CONFLICT,
}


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


def _issues_out(verdict: personalization_rows.RowVerdict) -> list[RowIssueOut]:
    """Everything the server has to say about one row, on the wire.

    Shared by the representative's table and the class link's single-row response (T9): the two
    audiences see different *rows*, but a name that will not fit is the same finding described the
    same way, and duplicating the mapping is how the two would drift apart.
    """
    return [
        RowIssueOut(
            code=issue.code,
            severity=issue.severity,
            field=issue.field,
            object_index=issue.object_index,
            characters=list(issue.characters),
            fitted_size_mm=issue.fitted_size_mm,
            required_size_mm=issue.required_size_mm,
            off_panel_mm=issue.off_panel_mm,
        )
        for issue in verdict.issues
    ]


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
        issues=_issues_out(verdict),
        fitted_sizes=dict(verdict.fitted_sizes),
        fitted_widths=dict(verdict.fitted_widths),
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


@router.get("")
async def list_sets(
    master_design_id: uuid.UUID = Query(...),
    owner: DesignOwner = Depends(get_set_owner),
    db: AsyncSession = Depends(get_session),
) -> list[PersonalizationSetOut]:
    """The rosters this session already opened against one master design (§7 item 1, phase-7 T23).

    **What this route exists for is resuming, not browsing.** The editor remembers the set it
    created for as long as the page lives; a reload ends that, and before this route the next click
    on "class list" had no way to ask whether a roster existed and so created a second, empty one
    beside the sixty names already typed — with the class link the graduates hold still pointing at
    the first. Answering "which rosters does this master have" is the whole fix.

    ``master_design_id`` is required: this is a lookup, not a listing of everything a session
    owns, and the filter is what carries the ownership check — an unknown or foreign master gets
    the generic ``personalization.set_not_found`` a foreign design gets, never an empty list
    (§13.1, anti-enumeration). A master that simply has no roster yet answers ``[]``, which is the
    precondition ``POST`` is for.

    **Oldest first**, and **closed rosters are included**: the service orders them so the original
    table leads (see :func:`~app.services.personalization.sets_for_master`), and ``entries_open``
    rides on each one so the caller can tell a roster still being filled in from one checkout has
    frozen — deciding that here would hide a finished class order from every future reader of this
    route.

    Not rate-limited, like the cheap ``GET /{set_id}``: it measures nothing. Two indexed queries and
    no scene build, which is also why it is safe on the same click as the limited ``POST``.
    """
    try:
        master, sets = await personalization_service.sets_for_master(
            db, owner, master_design_id=master_design_id
        )
    except personalization_service.PersonalizationError as exc:
        raise _http_error(exc) from exc
    return [
        _set_out(personalization_set, master, row_count=rows) for personalization_set, rows in sets
    ]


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


# --- The class link: self-service name entry (Phase-6 T9) --------------------------------------

public_router = APIRouter(prefix="/class", tags=["personalization"])
"""§7's "shareable design link" — a **separate router**, and that is the whole design.

The router above carries ``Depends(require_csrf)`` and resolves an owner on every route. Neither
applies here: the set's ``share_token`` is the entire credential (phase-6 Q11), there is no session,
no account and no CSRF token (§13.8), exactly like ``app/api/proof.py``'s tokenised §8 link. Making
that a second router rather than a per-route exemption means the CSRF guard cannot be lost from the
representative's routes by editing this one, and a route added to the wrong one is visibly in the
wrong block.

Because the token is the only credential, two properties matter, both borrowed from ``proof``:

* **Uniform 404.** Unknown and malformed tokens answer the same ``personalization.set_not_found``;
  distinguishing them would be an oracle to guess against.
* **Rate limited per IP** (§13.4 names this form explicitly), in its **own** bucket — a classmate
  and the representative must not be able to exhaust each other's budget.

Everything a classmate may see is decided in the service layer by the shape of
:class:`~app.services.personalization.ClassLink`, not by this router remembering to omit things.
"""


async def _enforce_class_link_rate_limit(request: Request, redis: Redis) -> None:
    """Fixed-window rate limit by client IP for the public form (§13.4).

    Its own key namespace, sized by its own settings: a graduating class typically arrives through
    one campus NAT, so this budget is shared by dozens of people who each cost two hits (load the
    form, submit it), while the representative's budget is one person driving a table. A shared
    counter would let either side deny the other.

    Covers the ``GET`` as well as the ``POST``: the submission shapes a name through harfbuzz
    against a freshly built scene, and the read resolves the master, so neither is free.
    """
    client_ip = request.client.host if request.client else "unknown"
    limiter = RateLimiter(redis)
    allowed = await limiter.hit(
        f"ratelimit:class-link:{client_ip}",
        limit=settings.class_link_rate_limit_max,
        window_seconds=settings.class_link_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": personalization_service.RATE_LIMITED},
        )


def _class_link_error(exc: personalization_service.PersonalizationError) -> HTTPException:
    """A refusal a **classmate** reads, so it says which of three different things went wrong.

    ``404`` the link does not exist; ``409`` it exists and has stopped accepting names (the order is
    placed — a state conflict, the status ``proof`` gives an already-approved proof); ``422`` the
    submission itself is wrong. The three are genuinely different situations for the person holding
    the link, and only the last one is worth them retyping anything.

    A :class:`~app.services.personalization.EntryRejected` carries the whole verdict, and it rides
    along in the detail: the blocking code alone would tell someone their name cannot be printed
    without telling them it is *too long* and by how much. Same shape as :func:`_import_error`
    attaching ``row`` and ``column``.
    """
    detail: dict[str, object] = {"code": exc.code}
    if isinstance(exc, personalization_service.EntryRejected):
        detail["issues"] = [issue.model_dump() for issue in _issues_out(exc.verdict)]
    return HTTPException(
        status_code=_CLASS_LINK_ERROR_STATUS.get(exc.code, status.HTTP_422_UNPROCESSABLE_CONTENT),
        detail=detail,
    )


@public_router.get("/{share_token}")
async def read_class_link(
    share_token: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> ClassLinkOut:
    """What the class link opens on: the fields to fill in, and which stole they go on (§7).

    Not the roster (phase-6 Q12) — see :class:`~app.schemas.personalization.ClassLinkOut` for what
    is absent and why. A closed link still answers ``200`` with ``entries_open: false``, so the page
    can say "this class has already ordered" rather than showing a broken link.
    """
    await _enforce_class_link_rate_limit(request, redis)
    try:
        link = await personalization_service.class_link(db, share_token)
    except personalization_service.PersonalizationError as exc:
        raise _class_link_error(exc) from exc
    return ClassLinkOut(
        fields=list(link.fields),
        stole_name_ar=link.stole_name_ar,
        stole_name_en=link.stole_name_en,
        thumbnail_url=link.thumbnail_url,
        entries_open=link.entries_open,
    )


@public_router.post("/{share_token}/entries", status_code=status.HTTP_201_CREATED)
async def submit_class_entry(
    share_token: str,
    payload: ClassEntrySubmitRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> ClassEntryOut:
    """One graduate types their own name in, and it appends to the roster (§7 supporting).

    The response is **this person's row and nothing else** (Q12), and it is measured, not echoed:
    the fit comes from shaping the name against the master's own panel geometry, so a name that
    will be pressed smaller than the design draws it says so here — while the person still has
    their one chance to shorten it (Q13).

    The master's design payload is never touched by this request. A classmate sends *values*; the
    canvas is derived server-side at checkout (Rule 3, Q6).
    """
    await _enforce_class_link_rate_limit(request, redis)
    try:
        entry, verdict = await personalization_service.submit_entry(db, share_token, payload.values)
    except personalization_service.PersonalizationError as exc:
        raise _class_link_error(exc) from exc
    except design_validation.DesignValidationError as exc:
        # The master itself no longer resolves — a font retired, a stole deactivated. Nothing the
        # classmate can act on, but its own `design.*` code so the representative can.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": exc.code}
        ) from exc
    # The **stored** row, not the submitted payload: a field the person left out is stored as `""`
    # and reported as their own `row_field_empty`, so echoing what they sent would show them a row
    # the roster does not hold.
    out = ClassEntryOut(
        values=dict(entry.field_values),
        status=verdict.status,
        blocks_checkout=verdict.blocks_checkout,
        issues=_issues_out(verdict),
        fitted_sizes=dict(verdict.fitted_sizes),
        fitted_widths=dict(verdict.fitted_widths),
    )
    await db.commit()
    return out
