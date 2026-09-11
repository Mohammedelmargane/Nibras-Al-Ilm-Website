"""Admin configurator-inventory CRUD routes (SPEC §11, §13.3, §13.6).

The admin-only write surface for the configurator inventory: stole styles and their panels, stole
colours, stole bases, vinyl colours, design fonts, clip art and templates — the data-driven §5.1
rule-engine rows (Rule 4), so an admin adding a stole colour changes the storefront with no code
deploy (the §15 acceptance claim).

A stole is a **colour cut in a style**, so three route groups describe it: ``/stole-colours`` (the
fabric facts), ``/stole-styles`` (the cut — a named, ordered set of print areas) and ``/stoles``
(the pair the shop actually sells, at its own price). A style's *geometry* is replaced as a whole
through ``PUT /stole-styles/{id}/panels`` and freezes once a design references the style (phase-7
D24 / Q14) — moving a panel under a saved design silently changes where that design's ink lands.
Every route is guarded at the router level by ``require_role(admin)`` + ``require_csrf`` (the
latter a no-op on the read GETs). Business logic lives in ``services/admin_configurator``;
these handlers only bind requests, drive storage for font bytes, and translate domain errors
into machine ``{"code": …}`` responses the client localizes (no user-facing literals in code).

Font binaries are validated by magic bytes, not filename/extension (§13.6), stored via the
``StorageBackend`` abstraction, and only their **URL** is persisted — never base64 (§13.3).
Clip-art uploads are judged by content too, but go further: an SVG is an executable document
format, so ``core/svgclipart`` reduces it to closed-contour geometry in millimetres and the
uploaded document is **discarded** — nothing unsanitised is ever stored or servable. Stole and
vinyl payloads are JSON. A **template** carries no upload at all: it names an existing
``Design`` id and the server copies that row's stole, method, canvas and thumbnail, so shop
catalogue content never carries client-supplied geometry (Rule 3). No pricing math (Rule 2); money
is carried as integer minor units.
"""

from __future__ import annotations

import hashlib
import uuid

from fastapi import (
    APIRouter,
    Depends,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_csrf, require_role
from app.core.fonttype import sniff_font
from app.core.storage import get_storage
from app.core.svgclipart import ClipArtRejected, sanitise_clip_art
from app.db.session import get_session
from app.models.user import UserRole
from app.schemas.admin_configurator import (
    ClipArtOut,
    ClipArtUpdate,
    FontOut,
    FontUpdate,
    StoleColourCreate,
    StoleColourOut,
    StoleColourUpdate,
    StoleCreate,
    StoleOut,
    StoleStyleCreate,
    StoleStyleGeometryIn,
    StoleStyleOut,
    StoleStyleUpdate,
    StoleUpdate,
    TemplateCreate,
    TemplateOut,
    TemplateUpdate,
    VinylColorCreate,
    VinylColorOut,
    VinylColorUpdate,
)
from app.services import admin_configurator as service

# Maximum bytes read from a font upload before rejecting — a web font, not an archive.
_MAX_FONT_BYTES = 10 * 1024 * 1024
# Maximum bytes read from a clip-art upload — a vector mark, not an illustration or a traced photo.
_MAX_CLIP_ART_BYTES = 1024 * 1024

router = APIRouter(
    prefix="/admin/configurator",
    tags=["admin"],
    dependencies=[Depends(require_role(UserRole.admin)), Depends(require_csrf)],
)


# --- Error mapping ----------------------------------------------------------

_ERROR_STATUS: dict[type[service.AdminConfiguratorError], tuple[int, str]] = {
    service.StoleNotFound: (status.HTTP_404_NOT_FOUND, "admin.stole_not_found"),
    service.StoleColourNotFound: (status.HTTP_404_NOT_FOUND, "admin.stole_colour_not_found"),
    service.StoleStyleNotFound: (status.HTTP_404_NOT_FOUND, "admin.stole_style_not_found"),
    service.StoleStyleCodeTaken: (status.HTTP_409_CONFLICT, "admin.style_code_taken"),
    service.StolePairTaken: (status.HTTP_409_CONFLICT, "admin.stole_pair_taken"),
    service.StoleStyleInUse: (status.HTTP_409_CONFLICT, "admin.style_in_use"),
    # The code comes off the exception (which of the two ids is bad); the entry fixes the status.
    service.StoleDimensionNotFound: (status.HTTP_422_UNPROCESSABLE_CONTENT, ""),
    service.DuplicatePanelRole: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "admin.duplicate_panel_role",
    ),
    service.PanelExceedsPlaten: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "admin.panel_exceeds_platen",
    ),
    service.ProductNotFound: (status.HTTP_422_UNPROCESSABLE_CONTENT, "admin.product_not_found"),
    service.VinylColorNotFound: (status.HTTP_404_NOT_FOUND, "admin.vinyl_color_not_found"),
    service.FontNotFound: (status.HTTP_404_NOT_FOUND, "admin.font_not_found"),
    service.FontFamilyTaken: (status.HTTP_409_CONFLICT, "admin.font_family_taken"),
    service.ClipArtNotFound: (status.HTTP_404_NOT_FOUND, "admin.clip_art_not_found"),
    service.TemplateNotFound: (status.HTTP_404_NOT_FOUND, "admin.template_not_found"),
    service.TemplateSourceDesignNotFound: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "admin.template_source_design_not_found",
    ),
    service.TemplateImageNotSupported: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "admin.template_image_not_supported",
    ),
}


def _http_error(exc: service.AdminConfiguratorError) -> HTTPException:
    status_code, detail = _ERROR_STATUS[type(exc)]
    # A few errors carry their own code (which of two ids was bad, which design rule failed); the
    # table then only fixes the status.
    return HTTPException(status_code=status_code, detail={"code": getattr(exc, "code", detail)})


# --- Stole colours ----------------------------------------------------------
# Route paths mirror their model's spelling, as the rest of this router does (``VinylColor`` →
# ``/vinyl-colors``, ``StoleColour`` → ``/stole-colours``).


@router.get("/stole-colours")
async def list_stole_colours(db: AsyncSession = Depends(get_session)) -> list[StoleColourOut]:
    colours = await service.list_colours(db)
    return [StoleColourOut.model_validate(c) for c in colours]


@router.post("/stole-colours", status_code=status.HTTP_201_CREATED)
async def create_stole_colour(
    payload: StoleColourCreate,
    db: AsyncSession = Depends(get_session),
) -> StoleColourOut:
    colour = await service.create_colour(db, payload)
    return StoleColourOut.model_validate(colour)


@router.get("/stole-colours/{colour_id}")
async def get_stole_colour(
    colour_id: int,
    db: AsyncSession = Depends(get_session),
) -> StoleColourOut:
    try:
        colour = await service.get_colour(db, colour_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleColourOut.model_validate(colour)


@router.patch("/stole-colours/{colour_id}")
async def update_stole_colour(
    colour_id: int,
    payload: StoleColourUpdate,
    db: AsyncSession = Depends(get_session),
) -> StoleColourOut:
    try:
        colour = await service.update_colour(db, colour_id, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleColourOut.model_validate(colour)


@router.delete("/stole-colours/{colour_id}")
async def deactivate_stole_colour(
    colour_id: int,
    db: AsyncSession = Depends(get_session),
) -> StoleColourOut:
    """Deactivate (soft-delete). Every pair cut in this colour then leaves the public picker."""
    try:
        colour = await service.deactivate_colour(db, colour_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleColourOut.model_validate(colour)


# --- Stole styles and their panels ------------------------------------------


@router.get("/stole-styles")
async def list_stole_styles(db: AsyncSession = Depends(get_session)) -> list[StoleStyleOut]:
    styles = await service.list_styles(db)
    return [StoleStyleOut.model_validate(s) for s in styles]


@router.post("/stole-styles", status_code=status.HTTP_201_CREATED)
async def create_stole_style(
    payload: StoleStyleCreate,
    db: AsyncSession = Depends(get_session),
) -> StoleStyleOut:
    """A new cut of stole, with its panels, in one request (§11, Rule 4)."""
    try:
        style = await service.create_style(db, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleStyleOut.model_validate(style)


@router.get("/stole-styles/{style_id}")
async def get_stole_style(
    style_id: int,
    db: AsyncSession = Depends(get_session),
) -> StoleStyleOut:
    try:
        style = await service.get_style(db, style_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleStyleOut.model_validate(style)


@router.patch("/stole-styles/{style_id}")
async def update_stole_style(
    style_id: int,
    payload: StoleStyleUpdate,
    db: AsyncSession = Depends(get_session),
) -> StoleStyleOut:
    """Labels, ``code``, the ``PriceTier`` edge and ``is_active`` — never geometry (D24 / Q14)."""
    try:
        style = await service.update_style(db, style_id, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleStyleOut.model_validate(style)


@router.put("/stole-styles/{style_id}/panels")
async def replace_stole_style_panels(
    style_id: int,
    payload: StoleStyleGeometryIn,
    db: AsyncSession = Depends(get_session),
) -> StoleStyleOut:
    """Replace the style's whole geometry — the panel set, the gap and the cross-axis alignment.

    ``PUT`` and not ``PATCH`` because the three are one thing: they all feed ``panel_layout``, and a
    design's absolute canvas coordinates mean nothing without every one of them. Refused with
    ``admin.style_in_use`` once a design references the style (phase-7 D24 / Q14).
    """
    try:
        style = await service.replace_style_panels(db, style_id, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleStyleOut.model_validate(style)


@router.delete("/stole-styles/{style_id}")
async def deactivate_stole_style(
    style_id: int,
    db: AsyncSession = Depends(get_session),
) -> StoleStyleOut:
    """Retire the cut (soft-delete). Placed orders keep rendering from their frozen snapshot."""
    try:
        style = await service.deactivate_style(db, style_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleStyleOut.model_validate(style)


# --- Stoles -----------------------------------------------------------------


@router.get("/stoles")
async def list_stoles(db: AsyncSession = Depends(get_session)) -> list[StoleOut]:
    stoles = await service.list_stoles(db)
    return [StoleOut.model_validate(s) for s in stoles]


@router.post("/stoles", status_code=status.HTTP_201_CREATED)
async def create_stole(
    payload: StoleCreate,
    db: AsyncSession = Depends(get_session),
) -> StoleOut:
    """Offer a colour in a style, at its own price — one cell of the matrix (§4, Rule 2)."""
    try:
        stole = await service.create_stole(db, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleOut.model_validate(stole)


@router.get("/stoles/{stole_id}")
async def get_stole(
    stole_id: int,
    db: AsyncSession = Depends(get_session),
) -> StoleOut:
    try:
        stole = await service.get_stole(db, stole_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleOut.model_validate(stole)


@router.patch("/stoles/{stole_id}")
async def update_stole(
    stole_id: int,
    payload: StoleUpdate,
    db: AsyncSession = Depends(get_session),
) -> StoleOut:
    try:
        stole = await service.update_stole(db, stole_id, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleOut.model_validate(stole)


@router.delete("/stoles/{stole_id}")
async def deactivate_stole(
    stole_id: int,
    db: AsyncSession = Depends(get_session),
) -> StoleOut:
    """Deactivate (soft-delete). Returns the updated row; never hard-deletes."""
    try:
        stole = await service.deactivate_stole(db, stole_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return StoleOut.model_validate(stole)


# --- Vinyl colours ----------------------------------------------------------


@router.get("/vinyl-colors")
async def list_vinyl_colors(db: AsyncSession = Depends(get_session)) -> list[VinylColorOut]:
    colors = await service.list_vinyl_colors(db)
    return [VinylColorOut.model_validate(c) for c in colors]


@router.post("/vinyl-colors", status_code=status.HTTP_201_CREATED)
async def create_vinyl_color(
    payload: VinylColorCreate,
    db: AsyncSession = Depends(get_session),
) -> VinylColorOut:
    color = await service.create_vinyl_color(db, payload)
    return VinylColorOut.model_validate(color)


@router.get("/vinyl-colors/{color_id}")
async def get_vinyl_color(
    color_id: int,
    db: AsyncSession = Depends(get_session),
) -> VinylColorOut:
    try:
        color = await service.get_vinyl_color(db, color_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return VinylColorOut.model_validate(color)


@router.patch("/vinyl-colors/{color_id}")
async def update_vinyl_color(
    color_id: int,
    payload: VinylColorUpdate,
    db: AsyncSession = Depends(get_session),
) -> VinylColorOut:
    try:
        color = await service.update_vinyl_color(db, color_id, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return VinylColorOut.model_validate(color)


@router.delete("/vinyl-colors/{color_id}")
async def deactivate_vinyl_color(
    color_id: int,
    db: AsyncSession = Depends(get_session),
) -> VinylColorOut:
    """Deactivate (soft-delete). Returns the updated row; never hard-deletes."""
    try:
        color = await service.deactivate_vinyl_color(db, color_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return VinylColorOut.model_validate(color)


# --- Fonts ------------------------------------------------------------------


@router.get("/fonts")
async def list_fonts(db: AsyncSession = Depends(get_session)) -> list[FontOut]:
    fonts = await service.list_fonts(db)
    return [FontOut.model_validate(f) for f in fonts]


@router.post("/fonts", status_code=status.HTTP_201_CREATED)
async def create_font(
    file: UploadFile,
    family_name: str = Form(min_length=1, max_length=128),
    supports_arabic: bool = Form(default=False),
    google_font_name: str | None = Form(default=None),
    # §4's per-family licensing rate (dirham). Defaults to 0, so an unlicensed upload is unchanged.
    licensing_fee: int = Form(default=0, ge=0),
    db: AsyncSession = Depends(get_session),
) -> FontOut:
    data = await file.read(_MAX_FONT_BYTES + 1)
    if len(data) > _MAX_FONT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={"code": "admin.font_too_large"},
        )
    sniffed = sniff_font(data)
    if sniffed is None:
        # Validated by content, never by the client-supplied extension (§13.6).
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={"code": "admin.unsupported_font_type"},
        )
    content_type, extension = sniffed
    file_sha256 = hashlib.sha256(data).hexdigest()

    storage = get_storage()
    key = f"fonts/{uuid.uuid4().hex}.{extension}"
    url = storage.save(key, data, content_type=content_type)

    try:
        font = await service.create_font(
            db,
            family_name=family_name,
            supports_arabic=supports_arabic,
            google_font_name=google_font_name,
            licensing_fee=licensing_fee,
            file_path=url,
            # The key, beside the URL: the render/measure tier reads these bytes back through the
            # StorageBackend to shape with them, and a URL cannot be reversed into an object
            # (phase-7 T12).
            storage_key=key,
            file_sha256=file_sha256,
        )
    except service.AdminConfiguratorError as exc:
        # Family name already taken — don't leave an orphan object behind.
        storage.delete(key)
        raise _http_error(exc) from exc
    return FontOut.model_validate(font)


@router.get("/fonts/{font_id}")
async def get_font(
    font_id: int,
    db: AsyncSession = Depends(get_session),
) -> FontOut:
    try:
        font = await service.get_font(db, font_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return FontOut.model_validate(font)


@router.patch("/fonts/{font_id}")
async def update_font(
    font_id: int,
    payload: FontUpdate,
    db: AsyncSession = Depends(get_session),
) -> FontOut:
    try:
        font = await service.update_font(db, font_id, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return FontOut.model_validate(font)


@router.delete("/fonts/{font_id}")
async def deactivate_font(
    font_id: int,
    db: AsyncSession = Depends(get_session),
) -> FontOut:
    """Deactivate (soft-delete). Returns the updated row; never hard-deletes."""
    try:
        font = await service.deactivate_font(db, font_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return FontOut.model_validate(font)


# --- Clip art ---------------------------------------------------------------


@router.get("/clip-art")
async def list_clip_art(db: AsyncSession = Depends(get_session)) -> list[ClipArtOut]:
    marks = await service.list_clip_art(db)
    return [ClipArtOut.model_validate(m) for m in marks]


@router.post("/clip-art", status_code=status.HTTP_201_CREATED)
async def create_clip_art(
    file: UploadFile,
    name_ar: str = Form(min_length=1, max_length=255),
    name_en: str = Form(min_length=1, max_length=255),
    category: str = Form(min_length=1, max_length=64),
    db: AsyncSession = Depends(get_session),
) -> ClipArtOut:
    """Upload a mark: sanitise, normalise, persist the geometry — the document is discarded.

    The uploaded SVG is never stored or served. :func:`~app.core.svgclipart.sanitise_clip_art`
    reduces it to closed contours in millimetres (§13.6 — judged by content, never by the
    filename), and only that geometry reaches the row, so no unsanitised markup can ever be handed
    back to a browser or to the render tier.
    """
    data = await file.read(_MAX_CLIP_ART_BYTES + 1)
    if len(data) > _MAX_CLIP_ART_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={"code": "admin.clip_art_too_large"},
        )
    try:
        artwork = sanitise_clip_art(data)
    except ClipArtRejected as exc:
        # One code per cause, so the admin is told what to fix — never silently stripped (§13.1).
        raise HTTPException(
            status_code=(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
                if exc.code == "not_svg"
                else status.HTTP_422_UNPROCESSABLE_CONTENT
            ),
            detail={"code": f"admin.clip_art_{exc.code}"},
        ) from exc

    mark = await service.create_clip_art(
        db,
        name_ar=name_ar,
        name_en=name_en,
        category=category,
        artwork=artwork,
    )
    return ClipArtOut.model_validate(mark)


@router.get("/clip-art/{clip_art_id}")
async def get_clip_art(
    clip_art_id: int,
    db: AsyncSession = Depends(get_session),
) -> ClipArtOut:
    try:
        mark = await service.get_clip_art(db, clip_art_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return ClipArtOut.model_validate(mark)


@router.patch("/clip-art/{clip_art_id}")
async def update_clip_art(
    clip_art_id: int,
    payload: ClipArtUpdate,
    db: AsyncSession = Depends(get_session),
) -> ClipArtOut:
    try:
        mark = await service.update_clip_art(db, clip_art_id, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return ClipArtOut.model_validate(mark)


@router.delete("/clip-art/{clip_art_id}")
async def deactivate_clip_art(
    clip_art_id: int,
    db: AsyncSession = Depends(get_session),
) -> ClipArtOut:
    """Deactivate (soft-delete). Returns the updated row; never hard-deletes."""
    try:
        mark = await service.deactivate_clip_art(db, clip_art_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return ClipArtOut.model_validate(mark)


# --- Templates --------------------------------------------------------------


@router.get("/templates")
async def list_templates(db: AsyncSession = Depends(get_session)) -> list[TemplateOut]:
    templates = await service.list_templates(db)
    return [TemplateOut.model_validate(t) for t in templates]


@router.post("/templates", status_code=status.HTTP_201_CREATED)
async def create_template(
    payload: TemplateCreate,
    db: AsyncSession = Depends(get_session),
) -> TemplateOut:
    """Promote a saved design to a template (§5.7, §11) — the canvas is copied server-side.

    The payload names a **design id**, never a canvas, so no client-supplied geometry can enter
    shop catalogue content (Rule 3). The source design is re-validated before the row is written;
    a failure answers with the underlying ``design.*`` code, so the admin is told what to fix in
    the editor rather than "invalid" (§13.1).
    """
    try:
        template = await service.create_template_from_design(
            db,
            design_id=payload.design_id,
            name_ar=payload.name_ar,
            name_en=payload.name_en,
            category=payload.category,
            sort_order=payload.sort_order,
        )
    except service.TemplateInvalid as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return TemplateOut.model_validate(template)


@router.get("/templates/{template_id}")
async def get_template(
    template_id: int,
    db: AsyncSession = Depends(get_session),
) -> TemplateOut:
    try:
        template = await service.get_template(db, template_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return TemplateOut.model_validate(template)


@router.patch("/templates/{template_id}")
async def update_template(
    template_id: int,
    payload: TemplateUpdate,
    db: AsyncSession = Depends(get_session),
) -> TemplateOut:
    try:
        template = await service.update_template(db, template_id, payload)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return TemplateOut.model_validate(template)


@router.delete("/templates/{template_id}")
async def deactivate_template(
    template_id: int,
    db: AsyncSession = Depends(get_session),
) -> TemplateOut:
    """Deactivate (soft-delete). Returns the updated row; never hard-deletes."""
    try:
        template = await service.deactivate_template(db, template_id)
    except service.AdminConfiguratorError as exc:
        raise _http_error(exc) from exc
    return TemplateOut.model_validate(template)
