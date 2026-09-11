"""Admin configurator-inventory write service (SPEC §11) — web-agnostic; the router stays thin.

Runs the ORM writes for the configurator inventory (``StoleStyle`` + ``StolePanel`` /
``StoleColour`` / ``StoleBase`` / ``VinylColor`` / ``DesignFont`` / ``ClipArt`` /
``DesignTemplate``) and raises domain errors that the router maps to machine
``{"code": …}`` responses (same shape as ``services/admin_catalogue``). These rows *are* the §5.1
rule-engine data (Rule 4): no hardcoded colours/methods/prices — every value comes from the
validated request. No pricing math (Rule 2); money stays integer minor units.

Rows are **soft-deleted** (``is_active = False``), never hard-deleted — the same as the catalogue,
and required because ``Design.stole_base_id`` is ``RESTRICT`` (a design must always resolve its
stole) and because a *frozen order's* design resolves its clip art by id (phase-5 Q3).

A stole's two dimensions — ``StoleStyle``/``StolePanel`` and ``StoleColour`` — became writable at
phase-7 T13, which is what makes §15's "adding a new stole colour changes the UI with no code
deployment" true of a new *cut* as well as a new colour. A style's geometry is written as a whole
and **freezes once a design references it** (phase-7 D24 / Q14): moving a panel under a saved
design silently changes where that design's ink lands relative to its print area.

Font ``family_name`` and style ``code`` are DB-unique, so their create/update guard uniqueness two
ways: an explicit pre-check for a clear error code, backed by a catch on ``IntegrityError`` so a
race still fails safely rather than 500-ing (mirrors the catalogue ``SlugTaken``/``SkuTaken``
handling). The ``StoleBase`` pair is guarded the same way against ``uq_stole_base_colour_style``.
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
from app.models.catalogue import Product
from app.models.configurator import (
    ClipArt,
    DesignFont,
    StoleBase,
    StoleColour,
    StolePanel,
    StoleStyle,
    VinylColor,
)
from app.models.design import Design
from app.models.template import DesignTemplate
from app.schemas.admin_configurator import (
    ClipArtUpdate,
    FontUpdate,
    StoleColourCreate,
    StoleColourUpdate,
    StoleCreate,
    StolePanelIn,
    StoleStyleCreate,
    StoleStyleGeometryIn,
    StoleStyleUpdate,
    StoleUpdate,
    TemplateUpdate,
    VinylColorCreate,
    VinylColorUpdate,
)
from app.services import design_validation

# The §5.4 platen ceiling a panel must fit inside, as ``Setting`` keys (phase-7 D24). Both ship at
# 0, meaning the check is off: how big the shop's press bed is, is a fact about the shop's own
# machine, and a number in code would be the hardcoded manufacturing rule Rule 4 exists to prevent.
# The same shape as ``configurator.min_text_height_mm`` / ``min_vinyl_stroke_mm``.
MAX_PANEL_WIDTH_SETTING = "configurator.max_panel_width_mm"
MAX_PANEL_HEIGHT_SETTING = "configurator.max_panel_height_mm"


class AdminConfiguratorError(Exception):
    """Base class for admin configurator-inventory domain errors."""


class StoleNotFound(AdminConfiguratorError):
    """No stole base with the given id."""


class StoleColourNotFound(AdminConfiguratorError):
    """No fabric colour with the given id."""


class StoleStyleNotFound(AdminConfiguratorError):
    """No stole style with the given id."""


class StoleStyleCodeTaken(AdminConfiguratorError):
    """Another style already uses the requested ``code``."""


class StolePairTaken(AdminConfiguratorError):
    """This colour is already offered in this style.

    One row per pair (``uq_stole_base_colour_style``): two prices for the same cut in the same
    colour is not a catalogue, it is an ambiguity the quote path would have to break arbitrarily.
    """


class StoleDimensionNotFound(AdminConfiguratorError):
    """A ``StoleBase`` payload names a colour or a style that does not exist.

    Distinct from ``StoleColourNotFound``/``StoleStyleNotFound``, which mean "the row you addressed
    is gone" (404). Here the addressed resource is a *stole*, and it is the payload that is wrong —
    a 422, the same split ``TemplateSourceDesignNotFound`` makes. Carries the specific code so the
    admin is told which of the two ids is bad (§13.1).
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class DuplicatePanelRole(AdminConfiguratorError):
    """Two panels of one style claim the same role.

    ``role`` is the identity that survives a style change — switching STANDARD → THREE_PLACE carries
    a design's content across by matching roles (``core.panels.panel_by_role``, which returns the
    first match). Two LEFTs make that carry-over pick one arbitrarily, so it is refused at the point
    the geometry is written rather than silently resolved later.
    """


class PanelExceedsPlaten(AdminConfiguratorError):
    """A panel is larger than the press bed recorded in the platen ``Setting`` rows (D24).

    A panel *is* the platen limit of one pressing (§5.4), so a panel bigger than the press is a
    print area the shop cannot run — a design placed against it validates happily and then cannot be
    manufactured, which is the Rule-1 failure arriving from the admin side.
    """


class StoleStyleInUse(AdminConfiguratorError):
    """A design already references this style, so its geometry is frozen (phase-7 D24 / Q14).

    Moving a panel under a saved design silently changes where that design's ink lands relative to
    its print area. Labels, ``code``, ``product_id`` and ``is_active`` stay editable; the shop's
    real operation — "retire this cut, add the new one" — is soft-delete plus create.
    """


class ProductNotFound(AdminConfiguratorError):
    """No catalogue product with the given id (the style's optional ``PriceTier`` edge)."""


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


# --- Stole colours ----------------------------------------------------------
# One dimension of the style x colour matrix: everything true of the *fabric* regardless of how it
# is cut, including ``allowed_methods`` ("sublimation does not work on dark fabrics", §5.1, is a
# property of the cloth). Fully editable, with no in-use freeze: narrowing a colour's methods under
# a saved design makes that design's next quote fail re-validation, which is Rule 3 doing its job —
# unlike panel geometry, nothing about it moves ink that the customer already placed.


async def list_colours(db: AsyncSession) -> Sequence[StoleColour]:
    """All fabric colours, active and inactive, ordered by id (admin view)."""
    result = await db.execute(select(StoleColour).order_by(StoleColour.id))
    return result.scalars().all()


async def get_colour(db: AsyncSession, colour_id: int) -> StoleColour:
    colour = await db.get(StoleColour, colour_id)
    if colour is None:
        raise StoleColourNotFound
    return colour


def _colour_fields(data: StoleColourCreate | StoleColourUpdate, *, partial: bool) -> dict:
    """Model dump with ``allowed_methods`` coerced to plain strings for the JSONB column."""
    fields = data.model_dump(exclude_unset=partial)
    if fields.get("allowed_methods") is not None:
        fields["allowed_methods"] = [str(method) for method in fields["allowed_methods"]]
    return fields


async def create_colour(db: AsyncSession, data: StoleColourCreate) -> StoleColour:
    colour = StoleColour(**_colour_fields(data, partial=False))
    db.add(colour)
    await db.commit()
    await db.refresh(colour)
    return colour


async def update_colour(db: AsyncSession, colour_id: int, data: StoleColourUpdate) -> StoleColour:
    colour = await get_colour(db, colour_id)
    for key, value in _colour_fields(data, partial=True).items():
        setattr(colour, key, value)
    await db.commit()
    await db.refresh(colour)
    return colour


async def deactivate_colour(db: AsyncSession, colour_id: int) -> StoleColour:
    """Soft-delete: the public read layer then drops every pair cut in this colour."""
    colour = await get_colour(db, colour_id)
    colour.is_active = False
    await db.commit()
    await db.refresh(colour)
    return colour


# --- Stole styles and their panels -------------------------------------------
# The other dimension: how a stole is cut. A style *is* its ordered panel set, so the geometry is
# written and replaced as a whole (:func:`replace_style_panels`) rather than panel by panel — the
# same reason ``scripts/seed.py:_upsert_style`` rewrites the list instead of merging it.


async def list_styles(db: AsyncSession) -> Sequence[StoleStyle]:
    """All styles with their panels, active and inactive, ordered by id (admin view)."""
    result = await db.execute(select(StoleStyle).order_by(StoleStyle.id))
    return result.scalars().all()


async def get_style(db: AsyncSession, style_id: int) -> StoleStyle:
    style = await db.get(StoleStyle, style_id)
    if style is None:
        raise StoleStyleNotFound
    return style


async def _style_code_conflict(
    db: AsyncSession, code: str, *, exclude_id: int | None = None
) -> bool:
    stmt = select(StoleStyle.id).where(StoleStyle.code == code)
    if exclude_id is not None:
        stmt = stmt.where(StoleStyle.id != exclude_id)
    return await db.scalar(stmt) is not None


async def _require_product(db: AsyncSession, product_id: int) -> None:
    """The style's optional ``PriceTier`` edge must name a product that exists (Phase-6 Q2)."""
    if await db.scalar(select(Product.id).where(Product.id == product_id)) is None:
        raise ProductNotFound


async def _style_in_use(db: AsyncSession, style_id: int) -> bool:
    """Whether any *live* design resolves its print areas through this style (phase-7 D24 / Q14).

    Designs and templates both reach a style through the pair they name, so the check joins through
    ``StoleBase`` rather than looking for a direct edge. **Placed orders are deliberately not
    counted:** an ``OrderItem`` carries its own layout snapshot (``stole_layout.freeze_style``) and
    never dereferences a live row, so editing a style cannot move ink on an order that has already
    been paid for — which is exactly why retiring a cut is safe while re-cutting one is not.
    """
    for model in (Design, DesignTemplate):
        stmt = (
            select(model.id)
            .join(StoleBase, model.stole_base_id == StoleBase.id)
            .where(StoleBase.stole_style_id == style_id)
            .limit(1)
        )
        if await db.scalar(stmt) is not None:
            return True
    return False


async def _validate_panels(db: AsyncSession, panels: Sequence[StolePanelIn]) -> None:
    """The two geometry rules that are not expressible in the schema (Rule 3, §13.1).

    Panels cannot *overlap*: they carry no coordinates, and ``core.panels.panel_layout`` packs them
    left to right from their widths plus one gap per boundary. What can go wrong is a repeated role
    and a panel the press cannot run — so those are what is checked.
    """
    roles = [panel.role for panel in panels]
    if len(set(roles)) != len(roles):
        raise DuplicatePanelRole

    # 0 disables the check (the shop has not measured its press yet) — same contract as the §5.4
    # minimums, and the same reader.
    max_width_mm = await design_validation.threshold_mm(db, MAX_PANEL_WIDTH_SETTING)
    max_height_mm = await design_validation.threshold_mm(db, MAX_PANEL_HEIGHT_SETTING)
    for panel in panels:
        if max_width_mm and panel.print_area_width_mm > max_width_mm:
            raise PanelExceedsPlaten
        if max_height_mm and panel.print_area_height_mm > max_height_mm:
            raise PanelExceedsPlaten


def _panel_rows(panels: Sequence[StolePanelIn]) -> list[StolePanel]:
    """The request's panels as rows, positioned by the order they arrived in.

    ``position`` is never client-supplied: it is left-to-right order on the canvas *and* the order
    artefacts are emitted in, so deriving it from the array makes duplicate or gapped positions
    impossible to express. Enum members are stored as their string values, matching the columns.
    """
    return [
        StolePanel(
            position=position,
            role=panel.role.value,
            print_area_width_mm=panel.print_area_width_mm,
            print_area_height_mm=panel.print_area_height_mm,
            orientation=panel.orientation.value,
            line_policy=panel.line_policy.value,
            default_align=panel.default_align.value,
        )
        for position, panel in enumerate(panels)
    ]


async def create_style(db: AsyncSession, data: StoleStyleCreate) -> StoleStyle:
    """A new cut of stole, with its panels, in one transaction.

    ``code`` uniqueness is guarded twice, like ``FontFamilyTaken``: a pre-check for a clear error
    code, backed by a catch on ``IntegrityError`` so a race fails safely rather than 500-ing.
    """
    await _validate_panels(db, data.panels)
    if data.product_id is not None:
        await _require_product(db, data.product_id)
    if await _style_code_conflict(db, data.code):
        raise StoleStyleCodeTaken

    style = StoleStyle(
        code=data.code,
        name_ar=data.name_ar,
        name_en=data.name_en,
        product_id=data.product_id,
        panel_gap_mm=data.panel_gap_mm,
        cross_align=data.cross_align.value,
        is_active=data.is_active,
        panels=_panel_rows(data.panels),
    )
    db.add(style)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise StoleStyleCodeTaken from exc
    await db.refresh(style)
    return style


async def update_style(db: AsyncSession, style_id: int, data: StoleStyleUpdate) -> StoleStyle:
    """Partial update of a style's labels and edges — never its geometry (phase-7 D24 / Q14).

    Allowed at any time, including once designs reference the style: none of these fields changes
    where ink lands. ``StoleStyleUpdate`` carries no geometry, so there is nothing to refuse here.
    """
    style = await get_style(db, style_id)
    fields = data.model_dump(exclude_unset=True)
    if fields.get("code") is not None and await _style_code_conflict(
        db, fields["code"], exclude_id=style_id
    ):
        raise StoleStyleCodeTaken
    if fields.get("product_id") is not None:
        await _require_product(db, fields["product_id"])

    for key, value in fields.items():
        setattr(style, key, value)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise StoleStyleCodeTaken from exc
    await db.refresh(style)
    return style


async def replace_style_panels(
    db: AsyncSession, style_id: int, data: StoleStyleGeometryIn
) -> StoleStyle:
    """Replace a style's whole geometry — refused once a design references it (phase-7 D24 / Q14).

    The old panel rows go via the relationship's ``delete-orphan`` cascade, so the style converges
    on exactly what was sent rather than accumulating stale print areas.
    """
    style = await get_style(db, style_id)
    if await _style_in_use(db, style_id):
        raise StoleStyleInUse
    await _validate_panels(db, data.panels)

    style.panel_gap_mm = data.panel_gap_mm
    style.cross_align = data.cross_align.value
    style.panels = _panel_rows(data.panels)
    await db.commit()
    await db.refresh(style)
    return style


async def deactivate_style(db: AsyncSession, style_id: int) -> StoleStyle:
    """Soft-delete: retire the cut. Allowed while designs reference it — the public read layer
    stops offering the pairs, placed orders keep rendering from their frozen snapshot, and a saved
    design still resolves the row it names (the edge is ``RESTRICT``, never a hard delete)."""
    style = await get_style(db, style_id)
    style.is_active = False
    await db.commit()
    await db.refresh(style)
    return style


# --- Stoles -----------------------------------------------------------------
# One cell of the matrix: a colour cut in a style, at its own price. Creating a row is how the shop
# *offers* a pair — a pair it does not sell simply has no row.


async def list_stoles(db: AsyncSession) -> Sequence[StoleBase]:
    """All stole bases, active and inactive, ordered by id (admin view)."""
    result = await db.execute(select(StoleBase).order_by(StoleBase.id))
    return result.scalars().all()


async def get_stole(db: AsyncSession, stole_id: int) -> StoleBase:
    stole = await db.get(StoleBase, stole_id)
    if stole is None:
        raise StoleNotFound
    return stole


async def _pair_conflict(
    db: AsyncSession, colour_id: int, style_id: int, *, exclude_id: int | None = None
) -> bool:
    stmt = select(StoleBase.id).where(
        StoleBase.stole_colour_id == colour_id, StoleBase.stole_style_id == style_id
    )
    if exclude_id is not None:
        stmt = stmt.where(StoleBase.id != exclude_id)
    return await db.scalar(stmt) is not None


async def _check_pair(
    db: AsyncSession, colour_id: int, style_id: int, *, exclude_id: int | None = None
) -> None:
    """Both dimensions must exist, and the pair must be new (§13.1 — a code, not a 500).

    Without this the FK and ``uq_stole_base_colour_style`` constraints are the only guard, and an
    admin naming a style that does not exist, or re-offering a pair, gets an ``IntegrityError``.
    """
    if await db.scalar(select(StoleColour.id).where(StoleColour.id == colour_id)) is None:
        raise StoleDimensionNotFound("admin.stole_colour_not_found")
    if await db.scalar(select(StoleStyle.id).where(StoleStyle.id == style_id)) is None:
        raise StoleDimensionNotFound("admin.stole_style_not_found")
    if await _pair_conflict(db, colour_id, style_id, exclude_id=exclude_id):
        raise StolePairTaken


async def create_stole(db: AsyncSession, data: StoleCreate) -> StoleBase:
    await _check_pair(db, data.stole_colour_id, data.stole_style_id)
    stole = StoleBase(**data.model_dump())
    db.add(stole)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise StolePairTaken from exc
    await db.refresh(stole)
    return stole


async def update_stole(db: AsyncSession, stole_id: int, data: StoleUpdate) -> StoleBase:
    stole = await get_stole(db, stole_id)
    fields = data.model_dump(exclude_unset=True)
    # Re-point either dimension and it is a different pair, so the same checks apply to the result.
    if "stole_colour_id" in fields or "stole_style_id" in fields:
        await _check_pair(
            db,
            fields.get("stole_colour_id", stole.stole_colour_id),
            fields.get("stole_style_id", stole.stole_style_id),
            exclude_id=stole_id,
        )

    for key, value in fields.items():
        setattr(stole, key, value)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise StolePairTaken from exc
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
    licensing_fee: int,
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
        licensing_fee=licensing_fee,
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
