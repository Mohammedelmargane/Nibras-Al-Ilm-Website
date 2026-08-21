"""Admin configurator-inventory CRUD routes (SPEC §11, §13.3, §13.6).

The admin-only write surface for the T1 configurator inventory: stole bases, vinyl colours and
design fonts — the data-driven §5.1 rule-engine rows (Rule 4), so an admin adding a stole colour
changes the storefront with no code deploy (the §15 acceptance claim). Every route is guarded at
the router level by ``require_role(admin)`` + ``require_csrf`` (the latter a no-op on the read
GETs). Business logic lives in ``services/admin_configurator``; these handlers only bind requests,
drive storage for font bytes, and translate domain errors into machine ``{"code": …}`` responses
the client localizes (no user-facing literals in code).

Font binaries are validated by magic bytes, not filename/extension (§13.6), stored via the
``StorageBackend`` abstraction, and only their **URL** is persisted — never base64 (§13.3). Stole
and vinyl payloads are JSON. No pricing math (Rule 2); money is carried as integer minor units.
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
from app.db.session import get_session
from app.models.user import UserRole
from app.schemas.admin_configurator import (
    FontOut,
    FontUpdate,
    StoleCreate,
    StoleOut,
    StoleUpdate,
    VinylColorCreate,
    VinylColorOut,
    VinylColorUpdate,
)
from app.services import admin_configurator as service

# Maximum bytes read from a font upload before rejecting — a web font, not an archive.
_MAX_FONT_BYTES = 10 * 1024 * 1024

router = APIRouter(
    prefix="/admin/configurator",
    tags=["admin"],
    dependencies=[Depends(require_role(UserRole.admin)), Depends(require_csrf)],
)


# --- Error mapping ----------------------------------------------------------

_ERROR_STATUS: dict[type[service.AdminConfiguratorError], tuple[int, str]] = {
    service.StoleNotFound: (status.HTTP_404_NOT_FOUND, "admin.stole_not_found"),
    service.VinylColorNotFound: (status.HTTP_404_NOT_FOUND, "admin.vinyl_color_not_found"),
    service.FontNotFound: (status.HTTP_404_NOT_FOUND, "admin.font_not_found"),
    service.FontFamilyTaken: (status.HTTP_409_CONFLICT, "admin.font_family_taken"),
}


def _http_error(exc: service.AdminConfiguratorError) -> HTTPException:
    code, detail = _ERROR_STATUS[type(exc)]
    return HTTPException(status_code=code, detail={"code": detail})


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
    stole = await service.create_stole(db, payload)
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
            file_path=url,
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
