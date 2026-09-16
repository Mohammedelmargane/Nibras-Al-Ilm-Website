"""Admin order management routes (SPEC §8, §10, §11).

The staff write surface over orders: a filterable queue, order detail, verifying a bank-transfer
payment (§10), driving the §8 status machine, and — since phase-7 T7 — serving §9's uploaded
artwork and its preview to the shop floor. Every route is guarded at the router level by
``require_role(admin | production_staff)`` (§11 — customers and guests excluded) + ``require_csrf``
(a no-op on the read GETs). Business logic lives in ``services/admin_orders``; these handlers bind
requests, resolve the display currency/locale, translate domain errors into machine ``{"code": …}``
responses the client localizes (no user-facing literals, Rule 5), and commit once per mutation.

No pricing math (Rule 2): the queue/detail read the frozen totals + itemised breakdown already on
the order.

**One field differs by role.** ``customer_email`` is admin-only (Phase-7 D7, resolving Q24); the
name, phone, delivery address and the graduates' names on a class line stay visible to
``production_staff``, which is why the three detail routes pass the caller's role down to
``build_detail`` instead of building the same response for everyone.
"""

from __future__ import annotations

import mimetypes
import uuid
from datetime import date
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_csrf, require_role
from app.core.session import SessionData
from app.core.storage import get_storage
from app.db.session import get_session
from app.models.configurator import PrintMethod
from app.models.order import Order, OrderStatus, PaymentMethod
from app.models.user import UserRole
from app.schemas.admin_order import (
    AdminOrderDetailOut,
    AdminOrderQueue,
    DesignCorrectionOut,
    DesignCorrectionRequest,
    OutgoingMessageOut,
    OutgoingMessagesOut,
    PaymentVerifyRequest,
    ProofApprovalRequest,
    StatusTransitionRequest,
)
from app.schemas.catalogue import Locale
from app.services import admin_design, design_validation, pricing, virusscan
from app.services import admin_orders as service
from app.services import proof as proof_service

# One guard object, referenced both at the router level and by the handlers that need to know
# *which* staff role is asking. FastAPI caches a dependency by the callable's identity, so reusing
# this instance means the guard runs once per request; calling `require_role(...)` a second time
# would build a second closure and run it again.
_staff = require_role(UserRole.admin, UserRole.production_staff)

router = APIRouter(
    prefix="/admin/orders",
    tags=["admin"],
    dependencies=[
        Depends(_staff),
        Depends(require_csrf),
    ],
)


# --- Error mapping ----------------------------------------------------------

_ERROR_STATUS: dict[type[service.AdminOrderError], tuple[int, str]] = {
    service.OrderNotFound: (status.HTTP_404_NOT_FOUND, "admin_orders.not_found"),
    service.IllegalTransition: (status.HTTP_409_CONFLICT, "admin_orders.illegal_transition"),
    service.CancellationNoteRequired: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "admin_orders.cancellation_note_required",
    ),
    service.PaymentNotVerifiable: (
        status.HTTP_409_CONFLICT,
        "admin_orders.payment_not_verifiable",
    ),
    service.WaybillNotShippable: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "admin_orders.waybill_not_shippable",
    ),
    # §9's staff-access gate (T4). The codes come from `services/virusscan`, not from this module's
    # `admin_orders.*` namespace: the same condition refuses the production render, and staff should
    # not have to learn that one wall has two names.
    service.ArtworkNotScanned: (status.HTTP_409_CONFLICT, virusscan.VIRUS_SCAN_PENDING),
    service.ArtworkInfected: (status.HTTP_409_CONFLICT, virusscan.VIRUS_SCAN_INFECTED),
    service.ArtworkNotFound: (status.HTTP_404_NOT_FOUND, "admin_orders.artwork_not_found"),
}


def _http_error(exc: service.AdminOrderError) -> HTTPException:
    code, detail = _ERROR_STATUS[type(exc)]
    return HTTPException(status_code=code, detail={"code": detail})


async def _load_or_404(db: AsyncSession, order_number: str) -> Order:
    order = await service.load_order(db, order_number)
    if order is None:
        raise _http_error(service.OrderNotFound(order_number))
    return order


# --- Queue + detail ---------------------------------------------------------


@router.get("")
async def list_orders(
    status_filter: OrderStatus | None = Query(default=None, alias="status"),
    payment_method: PaymentMethod | None = Query(default=None),
    # §11's "filterable by method (so the vinyl operator sees only vinyl jobs)" — the **print**
    # method frozen on the order's configured lines, not how the customer paid (Q16). Typed as the
    # enum, so an unknown value is a 422 rather than a silently empty queue.
    print_method: PrintMethod | None = Query(default=None),
    # §11's "production-day view": the calendar day, in the shop's own timezone (`reports.timezone`,
    # D30), on which an order went into production. Typed as a date, so a malformed value is a 422
    # rather than a silently unfiltered queue.
    production_day: date | None = Query(default=None),
    # The designer's worklist (T44): orders still waiting on the shop to finish artwork it generated
    # from a customer's guided answers. Tri-state on purpose — omitted is "don't care", and `false`
    # is the everything-else queue rather than a synonym for it.
    needs_design: bool | None = Query(default=None),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderQueue:
    orders, counts = await service.list_orders(
        db,
        status=status_filter,
        payment_method=payment_method,
        print_method=print_method,
        production_day=production_day,
        needs_design=needs_design,
    )
    currency = await pricing.resolve_currency(db)
    return AdminOrderQueue(
        orders=service.build_queue_items(orders),
        counts_by_status=counts,
        currency=currency,
    )


@router.get("/{order_number}")
async def get_order(
    order_number: str,
    locale: Locale = "ar",
    # The same guard object the router already applies, named here only so the handler can read
    # *which* role is asking — `build_detail` withholds `customer_email` from staff (D7).
    staff: SessionData = Depends(_staff),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderDetailOut:
    order = await _load_or_404(db, order_number)
    currency = await pricing.resolve_currency(db)
    return service.build_detail(
        order,
        locale=locale,
        currency=currency,
        role=staff.role,
        scan_states=await service.artwork_scan_states(db, order),
    )


# --- §9 artwork (phase-7 T7) ------------------------------------------------

# What the shop is handed when it opens a customer's print file. Both routes read the bytes back
# through the `StorageBackend` rather than answering with an address, because the `artwork/` prefix
# is deliberately absent from `core.storage.PUBLIC_STORAGE_PREFIXES` (§13.5) — the same shape
# `admin/production.download_file` uses for the same reason, and the reason the response models
# carry an id and no URL.


def _artwork_headers(disposition: str) -> dict[str, str]:
    """``nosniff`` on everything we hand staff (§13.6), plus how the browser should treat it.

    §9 accepts SVG, which a browser renders as a document, and PDF, which it renders inline. The
    file itself is therefore always an **attachment**: staff are downloading a print file, not
    browsing one, and the panel does not depend on inline rendering — it builds its own object URL.
    """
    return {"Content-Disposition": disposition, "X-Content-Type-Options": "nosniff"}


def _read_or_404(storage_key: str) -> bytes:
    """The stored bytes, or the same 404 a missing row answers.

    A key whose object is gone (pruned, unresolvable, moved by hand) is *"this file is not there"*
    to a staff member — never a stack trace naming a storage path.
    """
    try:
        return get_storage().read(storage_key)
    except (OSError, ValueError) as exc:
        raise _http_error(service.ArtworkNotFound(storage_key)) from exc


@router.get("/{order_number}/artwork/{asset_id}")
async def download_artwork(
    order_number: str,
    asset_id: uuid.UUID,
    db: AsyncSession = Depends(get_session),
) -> Response:
    """Stream one order's §9 artwork to staff — the file the job actually prints (§9, §11, §13.5).

    **Gated on the scan** (§9's last sentence): ``pending`` and ``infected`` both refuse, with
    ``virusscan.pending`` / ``virusscan.infected`` and a 409 — the same codes and the same wall the
    production render and the ``in_production`` transition put up, because it is the same wall.
    A box with no scanner configured leaves everything ``pending`` and therefore serves nothing
    (D15, fail closed).

    Read from the **live** asset row's key rather than the frozen snapshot's, because quarantine
    moves the object and the live row is the only thing that knows where the bytes are now. The two
    agree in every case this route actually serves.

    Named for the order it belongs to, so a folder of downloaded artwork does not become twelve
    files called ``poster.pdf``.
    """
    order = await _load_or_404(db, order_number)
    try:
        asset = await service.load_downloadable_artwork(db, order, asset_id)
    except service.AdminOrderError as exc:
        raise _http_error(exc) from exc

    data = _read_or_404(asset.storage_key)
    # The customer's own filename, kept: it is what they will name it when the shop asks about it.
    # `PurePosixPath(...).name` strips any path a client managed to smuggle into the upload.
    filename = f"{order.order_number}-{PurePosixPath(asset.original_filename).name}"
    return Response(
        content=data,
        media_type=asset.mime or "application/octet-stream",
        headers=_artwork_headers(f'attachment; filename="{filename}"'),
    )


@router.get("/{order_number}/artwork/{asset_id}/preview")
async def artwork_preview(
    order_number: str,
    asset_id: uuid.UUID,
    db: AsyncSession = Depends(get_session),
) -> Response:
    """§9's *"raster preview thumbnail for the admin view"* — the picture the panel shows.

    **Not gated on the scan** (D18). §9's gate names *the file*, and this is not the file: it is a
    PNG this server rendered with Pillow/cairosvg at upload, never the customer's bytes. Gating it
    would leave the admin view blank in exactly the window §9 asked for a preview to fill, and on an
    infected file the preview beside a quarantine notice is what lets an operator tell the customer
    what they sent. It stays behind this router's ``admin | production_staff`` guard — a preview is
    still the customer's artwork at a lower resolution, and it never becomes a public object.

    Read off the **frozen** snapshot (Rule 3), which is also what lets it keep answering after the
    live asset row is swept. A format T3 has no rasteriser for — a PDF or an EPS (D11) — has no
    preview at all, and that is a 404 rather than a placeholder image the panel would have to
    interpret; ``preview_available`` on the response model says so ahead of the request.
    """
    order = await _load_or_404(db, order_number)
    try:
        item = service.find_artwork_item(order, asset_id)
    except service.AdminOrderError as exc:
        raise _http_error(exc) from exc

    key = service.preview_key(item)
    if key is None:
        raise _http_error(service.ArtworkNotFound(str(asset_id)))
    return Response(
        content=_read_or_404(key),
        # Always a PNG — `preflight.render_thumbnail` emits nothing else — but guessed rather than
        # asserted, so a future rasteriser that emits something better is served correctly.
        media_type=mimetypes.guess_type(key)[0] or "image/png",
        headers=_artwork_headers("inline"),
    )


# --- Payment verification (§10) ---------------------------------------------


@router.post("/{order_number}/verify-payment")
async def verify_payment(
    order_number: str,
    payload: PaymentVerifyRequest,
    locale: Locale = "ar",
    session: SessionData = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderDetailOut:
    order = await _load_or_404(db, order_number)
    try:
        await service.verify_payment(
            db, order, actor=session.user_id or "system", reference=payload.reference
        )
    except service.AdminOrderError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    currency = await pricing.resolve_currency(db)
    return service.build_detail(
        order,
        locale=locale,
        currency=currency,
        role=session.role,
        scan_states=await service.artwork_scan_states(db, order),
    )


# --- Status transitions (§8, §11) -------------------------------------------


@router.get("/{order_number}/messages")
async def list_outgoing_messages(
    order_number: str,
    db: AsyncSession = Depends(get_session),
) -> OutgoingMessagesOut:
    """The messages worth sending this customer now, rendered with click-to-send links (§10, T35).

    §10 makes WhatsApp the shop's primary channel and the platform's own delivery is a stub, so
    every notification the system composes currently reaches nobody. This is the version that needs
    no provider: the shop opens a `wa.me` link with the message already written and presses send.

    Read-only, and it reports no delivery — a click-to-send link hands a message to a person and
    never learns whether they sent it. What it removes is retyping the message and looking up the
    number.
    """
    order = await _load_or_404(db, order_number)
    return OutgoingMessagesOut(
        messages=[
            OutgoingMessageOut(template=m.template, body=m.body, wa_url=m.wa_url)
            for m in await service.outgoing_messages(db, order)
        ]
    )


@router.post("/{order_number}/cash-payment")
async def record_cash_payment(
    order_number: str,
    locale: Locale = "ar",
    session: SessionData = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderDetailOut:
    """Record that the cash for a §10 cash order has arrived (T33).

    The counterpart to a cash order being allowed into production unpaid. It moves
    ``payment_status`` and the `Payment` sidecar and **not** the §8 status, because by the time the
    money arrives the order is already shipped or waiting at the counter, and pulling it back to
    ``payment_confirmed`` would rewrite its history to claim the money came first.

    No body: there is nothing to supply. Unlike a bank transfer there is no reference to check — the
    fact being recorded is that a person handed over cash.

    ``409`` for anything that is not a cash order still awaiting its money.
    """
    order = await _load_or_404(db, order_number)
    try:
        await service.record_cash_payment(db, order, actor=session.user_id or "system")
    except service.AdminOrderError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    currency = await pricing.resolve_currency(db)
    return service.build_detail(
        order,
        locale=locale,
        currency=currency,
        role=session.role,
        scan_states=await service.artwork_scan_states(db, order),
    )


@router.post("/{order_number}/proof-approval")
async def record_proof_approval(
    order_number: str,
    payload: ProofApprovalRequest,
    locale: Locale = "ar",
    session: SessionData = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderDetailOut:
    """Record an approval the customer gave out of band — WhatsApp, phone, or at the counter (T32).

    **Why the §8 gate needed a second door.** The customer's tokenised click was the only way
    ``proof_approved_at`` could ever be set, which made the gate unforgeable — and left an order
    whose customer would not click a link with **no path to production at all**. §10 makes WhatsApp
    the shop's primary channel, so "yes, print it" in a chat is the ordinary case, not an exception.

    **The customer's own click stays the better approval and the default.** ``proof_url`` is on the
    order detail so the shop can send the link itself; this route is for when that is not going to
    happen. The two are told apart permanently in the §8 audit log: the token path records
    ``actor="customer"``, this one records the staff member's id **and a mandatory note saying how
    the customer approved**. A gate anyone may open is weaker; a gate with a signature on it is not.

    Refuses ``409`` unless the order is sitting at ``proof_sent`` — the same precondition the
    customer's path has, so this cannot skip the proof being sent in the first place.
    """
    order = await _load_or_404(db, order_number)
    try:
        await proof_service.record_staff_approval(
            db,
            order,
            actor=session.user_id or "system",
            note=payload.note.strip(),
        )
    except proof_service.ProofNotPending as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "admin_orders.proof_not_pending"},
        ) from exc
    await db.commit()
    currency = await pricing.resolve_currency(db)
    return service.build_detail(
        order,
        locale=locale,
        currency=currency,
        role=session.role,
        scan_states=await service.artwork_scan_states(db, order),
    )


@router.post("/{order_number}/design-correction")
async def correct_design(
    order_number: str,
    payload: DesignCorrectionRequest,
    locale: Locale = "ar",
    session: SessionData = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> DesignCorrectionOut:
    """Correct the artwork on a placed order after the customer rejected the proof (§8, §11; T37).

    **The dead end this ends.** Rejecting a proof returns the order to a pre-proof state where the
    only offered action is "send the proof again" — but the proof renders from the **frozen**
    ``OrderItem.design_json``, and nothing could write that column after checkout. Re-sending
    produced a byte-identical proof of the design just rejected, so the shop looped and the order
    was effectively lost. This route is what makes the re-send mean something.

    **Only the artwork.** The stole, the method, the frozen panel geometry, the personalisation
    units, the quantity and the price are what was sold and are not editable here; a change to any
    of those is a different sale, whose honest route is cancel and re-order. The price the customer
    was quoted is kept even when today's rates would price the corrected artwork differently —
    ``price_delta`` reports that difference so the shop sees what it is absorbing, and it is written
    into the §8 audit note rather than charged.

    ``409`` once the §8 gate has opened (``admin_orders.design_not_editable``) — past
    ``proof_approved`` the customer has approved a specific document and material may be committed.
    ``422`` with the validator's own specific ``design.*`` code for artwork that cannot be
    manufactured, which is the same check against the same rows a customer's own save gets.
    """
    order = await _load_or_404(db, order_number)
    item = next((line for line in order.items if line.id == payload.item_id), None)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "admin_orders.item_not_found"},
        )
    try:
        result = await admin_design.correct_design(
            db,
            order,
            item,
            canvas_json=payload.canvas_json,
            actor=session.user_id or "system",
            note=payload.note,
        )
    except admin_design.DesignNotEditable as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "admin_orders.design_not_editable"},
        ) from exc
    except admin_design.ItemNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "admin_orders.item_not_configured"},
        ) from exc
    except admin_design.NoteRequired as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "admin_orders.correction_note_required"},
        ) from exc
    except design_validation.DesignValidationError as exc:
        # The customer's own codes, unchanged: a font that has left the catalogue or a colour now
        # out of stock refuses a staff correction for the same reason and with the same message.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc

    await db.commit()
    # Re-read the whole graph rather than `refresh(order)`: a refresh expires the lazy `items` /
    # `events` / `payment` relationships, and building the detail from it was a lazy load in an
    # async context — the correction committed and the route still answered 500. Expiring first
    # also picks up the revision row just written, which `load_order` would otherwise not see on
    # an item already in the identity map, so `revision_count` is current.
    db.expire_all()
    order = await _load_or_404(db, order_number)
    currency = await pricing.resolve_currency(db)
    return DesignCorrectionOut(
        order=service.build_detail(
            order,
            locale=locale,
            currency=currency,
            role=session.role,
            scan_states=await service.artwork_scan_states(db, order),
        ),
        price_delta=result.price_delta,
        invalidated_proof=result.invalidated_proof,
    )


@router.post("/{order_number}/transition")
async def transition_order(
    order_number: str,
    payload: StatusTransitionRequest,
    locale: Locale = "ar",
    session: SessionData = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderDetailOut:
    order = await _load_or_404(db, order_number)
    try:
        await service.transition_order(
            db,
            order,
            to_status=payload.to_status,
            actor=session.user_id or "system",
            note=payload.note,
            waybill_number=payload.waybill_number,
        )
    except service.AdminOrderError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    currency = await pricing.resolve_currency(db)
    return service.build_detail(
        order,
        locale=locale,
        currency=currency,
        role=session.role,
        scan_states=await service.artwork_scan_states(db, order),
    )
