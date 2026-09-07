"""Admin configurator-inventory write service (SPEC §11) — web-agnostic; the router stays thin.

Runs the ORM writes for the configurator inventory (``StoleBase`` / ``VinylColor`` / ``DesignFont``
/ ``ClipArt`` / ``DesignTemplate``) and raises domain errors that the router maps to machine
``{"code": …}`` responses (same shape as ``services/admin_catalogue``). These rows *are* the §5.1
rule-engine data (Rule 4): no hardcoded colours/methods/prices — every value comes from the
validated request. No pricing math (Rule 2); money stays integer minor units.

Rows are **soft-deleted** (``is_active = False``), never hard-deleted — the same as the catalogue,
and required because ``Design.stole_base_id`` is ``RESTRICT`` (a design must always resolve its
stole) and because a *frozen order's* design resolves its clip art by id (phase-5 Q3).
Font ``family_name`` is DB-unique, so its create/update guard uniqueness two ways: an
explicit pre-check for a clear error code, backed by a catch on ``IntegrityError`` so a race still
fails safely rather than 500-ing (mirrors the catalogue ``SlugTaken``/``SkuTaken`` handling).
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.fabric import canvas_objects, is_image
from app.core.svgclipart import NormalisedClipArt
from app.models.configurator import ClipArt, DesignFont, StoleBase, VinylColor
from app.models.design import Design
from app.models.template import DesignTemplate
from app.schemas.admin_configurator import (
    ClipArtUpdate,
    FontUpdate,
    StoleCreate,
    StoleUpdate,
    TemplateUpdate,
    VinylColorCreate,
    VinylColorUpdate,
)
from app.services import design_validation


class AdminConfiguratorError(Exception):
    """Base class for admin configurator-inventory domain errors."""


class StoleNotFound(AdminConfiguratorError):
    """No stole base with the given id."""


class VinylColorNotFound(AdminConfiguratorError):
    """No vinyl colour with the given id."""


class FontNotFound(AdminConfiguratorError):
    """No design font with the given id."""


class FontFamilyTaken(AdminConfiguratorError):
    """Another font already uses the requested family name."""


class ClipArtNotFound(AdminConfiguratorError):
    """No clip-art mark with the given id."""


class TemplateNotFound(AdminConfiguratorError):
    """No design template with the given id."""


class TemplateSourceDesignNotFound(AdminConfiguratorError):
    """The design a template was to be promoted from does not exist."""


class TemplateImageNotSupported(AdminConfiguratorError):
    """The source design places a customer image, which a template cannot carry.

    An ``UploadedAsset`` belongs to the session that uploaded it (Phase-5 T10), so a template
    referencing one is a template no other customer could ever load. Refused here, at authoring
    time, with a message the admin can act on — rather than shipping a row that fails for every
    customer who clicks it with a confusing "that image is not available in this session".
    """


class TemplateInvalid(AdminConfiguratorError):
    """The source design does not pass server-side validation, so it must not become a template.

    Carries the underlying ``design.*`` code from :mod:`app.services.design_validation`, so the
    admin is told exactly what is wrong (text off the platen, a retired vinyl colour, …) rather
    than "invalid" (§13.1 — a specific error, never a silent correction).
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# --- Stoles -----------------------------------------------------------------


async def list_stoles(db: AsyncSession) -> Sequence[StoleBase]:
    """All stole bases, active and inactive, ordered by id (admin view)."""
    result = await db.execute(select(StoleBase).order_by(StoleBase.id))
    return result.scalars().all()


async def get_stole(db: AsyncSession, stole_id: int) -> StoleBase:
    stole = await db.get(StoleBase, stole_id)
    if stole is None:
        raise StoleNotFound
    return stole


def _stole_fields(data: StoleCreate | StoleUpdate, *, partial: bool) -> dict:
    """Model dump with ``allowed_methods`` coerced to plain strings for the JSONB column."""
    fields = data.model_dump(exclude_unset=partial)
    if "allowed_methods" in fields and fields["allowed_methods"] is not None:
        fields["allowed_methods"] = [str(m) for m in fields["allowed_methods"]]
    return fields


async def create_stole(db: AsyncSession, data: StoleCreate) -> StoleBase:
    stole = StoleBase(**_stole_fields(data, partial=False))
    db.add(stole)
    await db.commit()
    await db.refresh(stole)
    return stole


async def update_stole(db: AsyncSession, stole_id: int, data: StoleUpdate) -> StoleBase:
    stole = await get_stole(db, stole_id)
    for key, value in _stole_fields(data, partial=True).items():
        setattr(stole, key, value)
    await db.commit()
    await db.refresh(stole)
    return stole


async def deactivate_stole(db: AsyncSession, stole_id: int) -> StoleBase:
    """Soft-delete: set ``is_active = False``; the public read layer then hides it."""
    stole = await get_stole(db, stole_id)
    stole.is_active = False
    await db.commit()
    await db.refresh(stole)
    return stole


# --- Vinyl colours ----------------------------------------------------------


async def list_vinyl_colors(db: AsyncSession) -> Sequence[VinylColor]:
    """All vinyl colours, active and inactive, ordered by id (admin view)."""
    result = await db.execute(select(VinylColor).order_by(VinylColor.id))
    return result.scalars().all()


async def get_vinyl_color(db: AsyncSession, color_id: int) -> VinylColor:
    color = await db.get(VinylColor, color_id)
    if color is None:
        raise VinylColorNotFound
    return color


async def create_vinyl_color(db: AsyncSession, data: VinylColorCreate) -> VinylColor:
    color = VinylColor(**data.model_dump())
    db.add(color)
    await db.commit()
    await db.refresh(color)
    return color


async def update_vinyl_color(db: AsyncSession, color_id: int, data: VinylColorUpdate) -> VinylColor:
    color = await get_vinyl_color(db, color_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(color, key, value)
    await db.commit()
    await db.refresh(color)
    return color


async def deactivate_vinyl_color(db: AsyncSession, color_id: int) -> VinylColor:
    color = await get_vinyl_color(db, color_id)
    color.is_active = False
    await db.commit()
    await db.refresh(color)
    return color


# --- Fonts ------------------------------------------------------------------


async def list_fonts(db: AsyncSession) -> Sequence[DesignFont]:
    """All design fonts, active and inactive, ordered by family name (admin view)."""
    result = await db.execute(select(DesignFont).order_by(DesignFont.family_name))
    return result.scalars().all()


async def get_font(db: AsyncSession, font_id: int) -> DesignFont:
    font = await db.get(DesignFont, font_id)
    if font is None:
        raise FontNotFound
    return font


async def _family_conflict(
    db: AsyncSession, family_name: str, *, exclude_id: int | None = None
) -> bool:
    stmt = select(DesignFont.id).where(DesignFont.family_name == family_name)
    if exclude_id is not None:
        stmt = stmt.where(DesignFont.id != exclude_id)
    return await db.scalar(stmt) is not None


async def create_font(
    db: AsyncSession,
    *,
    family_name: str,
    supports_arabic: bool,
    google_font_name: str | None,
    file_path: str,
    storage_key: str,
    file_sha256: str,
) -> DesignFont:
    """Persist a font row pointing at an already-uploaded ``file_path`` (never base64, §13.3).

    ``storage_key`` is the same object's key. Both are recorded because they answer different
    questions: the URL is what the editor fetches, the key is what the render/measure tier reads
    the binary back through to shape with it (phase-7 T12, §5.8-6).
    """
    if await _family_conflict(db, family_name):
        raise FontFamilyTaken

    font = DesignFont(
        family_name=family_name,
        supports_arabic=supports_arabic,
        google_font_name=google_font_name,
        file_path=file_path,
        storage_key=storage_key,
        file_sha256=file_sha256,
        is_active=True,
    )
    db.add(font)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise FontFamilyTaken from exc
    await db.refresh(font)
    return font


async def update_font(db: AsyncSession, font_id: int, data: FontUpdate) -> DesignFont:
    font = await get_font(db, font_id)
    fields = data.model_dump(exclude_unset=True)
    if "family_name" in fields and await _family_conflict(
        db, fields["family_name"], exclude_id=font_id
    ):
        raise FontFamilyTaken

    for key, value in fields.items():
        setattr(font, key, value)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise FontFamilyTaken from exc
    await db.refresh(font)
    return font


async def deactivate_font(db: AsyncSession, font_id: int) -> DesignFont:
    font = await get_font(db, font_id)
    font.is_active = False
    await db.commit()
    await db.refresh(font)
    return font


# --- Clip art ---------------------------------------------------------------


async def list_clip_art(db: AsyncSession) -> Sequence[ClipArt]:
    """All clip-art marks, active and inactive, ordered by category then name (admin view)."""
    result = await db.execute(select(ClipArt).order_by(ClipArt.category, ClipArt.name_en))
    return result.scalars().all()


async def get_clip_art(db: AsyncSession, clip_art_id: int) -> ClipArt:
    clip_art = await db.get(ClipArt, clip_art_id)
    if clip_art is None:
        raise ClipArtNotFound
    return clip_art


async def create_clip_art(
    db: AsyncSession,
    *,
    name_ar: str,
    name_en: str,
    category: str,
    artwork: NormalisedClipArt,
) -> ClipArt:
    """Persist a mark from **already-sanitised** artwork (:mod:`app.core.svgclipart`).

    The geometry arrives normalised: this service never sees the uploaded document, so there is no
    path by which unsanitised SVG reaches a row.
    """
    clip_art = ClipArt(
        name_ar=name_ar,
        name_en=name_en,
        category=category,
        svg_path=artwork.path_d,
        view_width_mm=artwork.view_width_mm,
        view_height_mm=artwork.view_height_mm,
        content_sha256=artwork.content_sha256,
        is_active=True,
    )
    db.add(clip_art)
    await db.commit()
    await db.refresh(clip_art)
    return clip_art


async def update_clip_art(db: AsyncSession, clip_art_id: int, data: ClipArtUpdate) -> ClipArt:
    """Metadata only — the geometry is derived from the upload and is replaced by re-uploading."""
    clip_art = await get_clip_art(db, clip_art_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(clip_art, key, value)
    await db.commit()
    await db.refresh(clip_art)
    return clip_art


async def deactivate_clip_art(db: AsyncSession, clip_art_id: int) -> ClipArt:
    """Soft-delete. Never a hard delete: a frozen order's design references the mark by id, so a
    deleted row would make an already-sold design unrenderable (phase-5 Q3)."""
    clip_art = await get_clip_art(db, clip_art_id)
    clip_art.is_active = False
    await db.commit()
    await db.refresh(clip_art)
    return clip_art


# --- Templates --------------------------------------------------------------


async def list_templates(db: AsyncSession) -> Sequence[DesignTemplate]:
    """All templates, active and inactive, in the shop's display order (admin view)."""
    result = await db.execute(
        select(DesignTemplate).order_by(DesignTemplate.sort_order, DesignTemplate.name_en)
    )
    return result.scalars().all()


async def get_template(db: AsyncSession, template_id: int) -> DesignTemplate:
    template = await db.get(DesignTemplate, template_id)
    if template is None:
        raise TemplateNotFound
    return template


async def create_template_from_design(
    db: AsyncSession,
    *,
    design_id: uuid.UUID,
    name_ar: str,
    name_en: str,
    category: str,
    sort_order: int,
) -> DesignTemplate:
    """Promote a saved ``Design`` to a shop template (§5.7, §11) — the canvas is copied here.

    **The admin names a design, never a canvas** (Rule 3, decided with the product owner
    2026-08-29). Everything that defines the template — the stole, the method, the geometry, the
    thumbnail — is read off the source row, so no client-supplied geometry can enter shop catalogue
    content by this path.

    Two gates before the row exists, in the order the admin can act on them:

    1. **No customer images.** See :class:`TemplateImageNotSupported`.
    2. **It must validate.** The same :func:`~app.services.design_validation.validate_design` a
       customer's save runs, so a template that could not be loaded never reaches the library. No
       ``asset_owner`` is passed and none is needed — step 1 has already established there is no
       image to attribute.

    The canvas is deep-copied: the template and the design it came from must not share a mutable
    JSONB value, or editing either would silently rewrite the other.
    """
    design = await db.get(Design, design_id)
    if design is None:
        raise TemplateSourceDesignNotFound

    if any(is_image(obj) for obj in canvas_objects(design.canvas_json)):
        raise TemplateImageNotSupported

    try:
        await design_validation.validate_design(
            db,
            stole_base_id=design.stole_base_id,
            method=design.method,
            canvas_json=design.canvas_json,
        )
    except design_validation.DesignValidationError as exc:
        raise TemplateInvalid(exc.code) from exc

    template = DesignTemplate(
        name_ar=name_ar,
        name_en=name_en,
        stole_base_id=design.stole_base_id,
        method=design.method,
        canvas_json=copy.deepcopy(design.canvas_json),
        thumbnail_url=design.thumbnail_url,
        category=category,
        sort_order=sort_order,
        is_active=True,
    )
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return template


async def update_template(
    db: AsyncSession, template_id: int, data: TemplateUpdate
) -> DesignTemplate:
    """Metadata only — the stole, method and canvas are derived from the source design at create,
    exactly as clip-art geometry is derived from its upload. Re-arting a template is a new one."""
    template = await get_template(db, template_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(template, key, value)
    await db.commit()
    await db.refresh(template)
    return template


async def deactivate_template(db: AsyncSession, template_id: int) -> DesignTemplate:
    """Soft-delete, like every other row here. A customer's design is a *copy*, so nothing points
    back at this row — but a retired template that reappeared on the next seed run, or that an
    admin could not un-retire, would be a worse surprise than a flag."""
    template = await get_template(db, template_id)
    template.is_active = False
    await db.commit()
    await db.refresh(template)
    return template
