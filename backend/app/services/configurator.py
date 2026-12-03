"""Configurator inventory read service (SPEC §5.1, §5.7, §12) — web-agnostic; routers stay thin.

Runs the async ORM queries over the configurator inventory (``StoleBase`` / ``VinylColor`` /
``DesignFont`` / ``ClipArt`` / ``DesignTemplate``), resolves bilingual fields for the requested
locale with graceful fallback (SPEC §12), and returns the public Pydantic schemas. This is a
**pure read** over DB rows — the data-driven §5.1 rule engine's inputs — so adding a stole colour
changes the API response with
no code change (Rule 4 / §15). No pricing math (Rule 2); money is passed through as integer
dirham. Only active rows are exposed (``is_active`` is the soft-delete flag, like the catalogue).
"""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.configurator import (
    ClipArt,
    DesignFont,
    PrintMethod,
    StoleBase,
    StoleColour,
    StoleStyle,
    VinylColor,
)
from app.models.setting import Setting
from app.models.template import DesignTemplate
from app.schemas.catalogue import Locale
from app.schemas.configurator import (
    ClipArtListOut,
    ConfiguratorConfigOut,
    FontOut,
    PanelOut,
    PublicClipArtOut,
    PublicTemplateOut,
    StoleColourOut,
    StoleListOut,
    StoleOut,
    StoleStyleOut,
    TemplateListOut,
    VinylColorListOut,
    VinylColorOut,
)
from app.services import assets as asset_service
from app.services.design_validation import MAX_VINYL_COLORS_SETTING
from app.services.pricing import resolve_currency

# Rule-4 config Setting keys (Q8/Q9). The cap key is shared with the T5 validator so the UI gate and
# the server check can never read different caps. The reasons are per-method, bilingual.
_DEFAULT_MAX_VINYL_COLORS = 4
_METHOD_DISABLED_REASON_PREFIX = "configurator.method_disabled_reason"


def _pick(ar: str | None, en: str | None, locale: str) -> str | None:
    """Resolve a bilingual pair for ``locale`` with fallback to the other locale (SPEC §12)."""
    primary, secondary = (ar, en) if locale == "ar" else (en, ar)
    return primary if primary else secondary


def _stole_out(stole: StoleBase) -> StoleOut:
    """One cell of the matrix — the pair's id and price; no names, those live on the dimensions."""
    return StoleOut(
        id=stole.id,
        style_id=stole.stole_style_id,
        colour_id=stole.stole_colour_id,
        base_price=stole.base_price,
    )


def _colour_out(colour: StoleColour, locale: str) -> StoleColourOut:
    return StoleColourOut(
        id=colour.id,
        name=_pick(colour.name_ar, colour.name_en, locale) or "",
        hex=colour.hex,
        fabric_type=colour.fabric_type,
        allowed_methods=list(colour.allowed_methods),
    )


def _style_out(style: StoleStyle, locale: str) -> StoleStyleOut:
    """A style and its panels for ``locale`` (§12 — the name is bilingual, the code is not)."""
    return StoleStyleOut(
        id=style.id,
        code=style.code,
        name=_pick(style.name_ar, style.name_en, locale) or "",
        panel_gap_mm=style.panel_gap_mm,
        cross_align=style.cross_align,
        panels=[
            PanelOut(
                role=panel.role,
                print_area_width_mm=panel.print_area_width_mm,
                print_area_height_mm=panel.print_area_height_mm,
                orientation=panel.orientation,
                line_policy=panel.line_policy,
                default_align=panel.default_align,
            )
            for panel in style.panels
        ],
    )


def _vinyl_out(color: VinylColor, locale: str) -> VinylColorOut:
    return VinylColorOut(
        id=color.id,
        name=_pick(color.name_ar, color.name_en, locale) or "",
        hex=color.hex,
        finish=color.finish.value,
        price_per_press=color.price_per_press,
        stock_length_mm=color.stock_length_mm,
    )


def _font_out(font: DesignFont) -> FontOut:
    return FontOut(
        id=font.id,
        family_name=font.family_name,
        supports_arabic=font.supports_arabic,
        google_font_name=font.google_font_name,
        file_path=font.file_path,
    )


async def list_stoles(db: AsyncSession, locale: Locale) -> StoleListOut:
    """The two product dimensions plus every pair the shop sells (§5.1, §4).

    Only pairs whose colour *and* style are both active are listed: retiring either must remove the
    combination from the picker without touching the eleven other rows. The dimensions are filtered
    to those that actually appear in a listed pair, so a style with no offerings does not render as
    a choice that leads nowhere.
    """
    result = await db.execute(
        select(StoleBase)
        .join(StoleBase.colour)
        .join(StoleBase.style)
        .where(
            StoleBase.is_active.is_(True),
            StoleColour.is_active.is_(True),
            StoleStyle.is_active.is_(True),
        )
        .order_by(StoleBase.id)
    )
    stoles = result.scalars().all()

    styles: dict[int, StoleStyle] = {}
    colours: dict[int, StoleColour] = {}
    for stole in stoles:
        styles.setdefault(stole.stole_style_id, stole.style)
        colours.setdefault(stole.stole_colour_id, stole.colour)

    return StoleListOut(
        styles=[_style_out(style, locale) for _, style in sorted(styles.items())],
        colours=[_colour_out(colour, locale) for _, colour in sorted(colours.items())],
        stoles=[_stole_out(stole) for stole in stoles],
        currency=await resolve_currency(db),
        locale=locale,
    )


async def list_vinyl_colors(db: AsyncSession, locale: Locale) -> VinylColorListOut:
    """Active vinyl colours; each carries ``stock_length_mm`` so the UI greys out-of-stock ones."""
    result = await db.execute(
        select(VinylColor).where(VinylColor.is_active.is_(True)).order_by(VinylColor.id)
    )
    colors = result.scalars().all()
    return VinylColorListOut(
        colors=[_vinyl_out(c, locale) for c in colors],
        currency=await resolve_currency(db),
        locale=locale,
    )


async def _setting(db: AsyncSession, key: str) -> str | None:
    return await db.scalar(select(Setting.value).where(Setting.key == key))


async def get_config(db: AsyncSession, locale: Locale) -> ConfiguratorConfigOut:
    """The §5.1 rule-engine config: the vinyl-colour cap + per-method disabled-reason tooltips.

    Both come from ``Setting`` rows (Rule 4). The cap falls back to the seed default when unset or
    unparseable; each reason resolves bilingually with the same ``_pick`` fallback as the names
    (SPEC §12), and a method with no reason set is simply omitted from the map. The §5.7
    background-removal flag rides along for the same reason: it is a capability the shop switches
    on, and the editor must not offer a control the server would refuse.
    """
    raw_max = await _setting(db, MAX_VINYL_COLORS_SETTING)
    try:
        max_vinyl_colors = int(raw_max) if raw_max is not None else _DEFAULT_MAX_VINYL_COLORS
    except ValueError:
        max_vinyl_colors = _DEFAULT_MAX_VINYL_COLORS

    reasons: dict[str, str] = {}
    for method in (PrintMethod.sublimation.value, PrintMethod.vinyl.value):
        ar = await _setting(db, f"{_METHOD_DISABLED_REASON_PREFIX}.{method}.ar")
        en = await _setting(db, f"{_METHOD_DISABLED_REASON_PREFIX}.{method}.en")
        resolved = _pick(ar, en, locale)
        if resolved:
            reasons[method] = resolved

    return ConfiguratorConfigOut(
        max_vinyl_colors=max_vinyl_colors,
        method_disabled_reasons=reasons,
        background_removal=await asset_service.background_removal_enabled(db),
        locale=locale,
    )


def _clip_art_out(row: ClipArt, locale: str) -> PublicClipArtOut:
    return PublicClipArtOut(
        id=row.id,
        name=_pick(row.name_ar, row.name_en, locale) or "",
        category=row.category,
        svg_path=row.svg_path,
        view_width_mm=row.view_width_mm,
        view_height_mm=row.view_height_mm,
    )


def _escape_like(term: str) -> str:
    r"""Escape ``%``/``_``/``\`` so a literal search term is not read as a LIKE wildcard."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def list_clip_art(
    db: AsyncSession,
    locale: Locale,
    *,
    q: str | None = None,
    category: str | None = None,
    limit: int,
    offset: int,
) -> ClipArtListOut:
    """A page of active clip-art marks for the customer picker (SPEC §5.7, §12, §14).

    ``q`` searches **both** ``name_ar`` and ``name_en`` (§12 — an Arabic term must find a mark whose
    Arabic name matches), ``category`` filters exactly. Only active rows are exposed (a retired mark
    is never offered, though a frozen order still resolves it — the renderer skips the ``is_active``
    filter, T4). ``categories`` is the **unfiltered** distinct active set so the picker's chips are
    stable across searches; ``total`` counts the filtered matches for pagination.
    """
    conditions = [ClipArt.is_active.is_(True)]
    if q:
        pattern = f"%{_escape_like(q)}%"
        conditions.append(
            or_(
                ClipArt.name_ar.ilike(pattern, escape="\\"),
                ClipArt.name_en.ilike(pattern, escape="\\"),
            )
        )
    if category:
        conditions.append(ClipArt.category == category)

    total = await db.scalar(select(func.count()).select_from(ClipArt).where(*conditions)) or 0
    items_stmt = (
        select(ClipArt)
        .where(*conditions)
        .order_by(ClipArt.category, ClipArt.name_en)
        .limit(limit)
        .offset(offset)
    )
    rows = (await db.execute(items_stmt)).scalars().all()
    categories_stmt = (
        select(ClipArt.category)
        .where(ClipArt.is_active.is_(True))
        .distinct()
        .order_by(ClipArt.category)
    )
    categories = (await db.execute(categories_stmt)).scalars().all()

    return ClipArtListOut(
        items=[_clip_art_out(row, locale) for row in rows],
        total=total,
        categories=list(categories),
        locale=locale,
    )


async def list_fonts(db: AsyncSession, *, supports_arabic: bool | None = None) -> list[FontOut]:
    """Active design fonts, optionally filtered by ``supports_arabic`` (SPEC §5.7)."""
    stmt = select(DesignFont).where(DesignFont.is_active.is_(True))
    if supports_arabic is not None:
        stmt = stmt.where(DesignFont.supports_arabic.is_(supports_arabic))
    result = await db.execute(stmt.order_by(DesignFont.family_name))
    return [_font_out(f) for f in result.scalars().all()]


def _template_out(row: DesignTemplate, locale: str) -> PublicTemplateOut:
    return PublicTemplateOut(
        id=row.id,
        name=_pick(row.name_ar, row.name_en, locale) or "",
        category=row.category,
        thumbnail_url=row.thumbnail_url,
        stole_base_id=row.stole_base_id,
        method=row.method.value,
    )


async def list_templates(
    db: AsyncSession,
    locale: Locale,
    *,
    category: str | None = None,
) -> TemplateListOut:
    """The pre-built designs a customer can start from (SPEC §5.7, §12).

    Only **offerable** templates are listed, and the two filters answer one question — *can a
    customer actually load this?*

    * The row itself, its stole, and both halves of that stole (colour and style) must all be
      active. Any of them retired and the template's platen no longer exists.
    * Its ``method`` must still be in the fabric's ``allowed_methods`` (Rule 4 — the §5.1 gate
      lives on the row, not in code). A colour that stops taking sublimation retires every
      sublimation template on it, without anyone editing a template.

    The method check is applied in Python rather than SQL because ``allowed_methods`` is a JSONB
    array and the offerable set is small catalogue content; the alternative is a containment
    operator that reads worse than the rule it encodes.

    ``categories`` is computed over the offerable set **before** ``category`` narrows it, so the
    picker's chips stay stable and none of them leads to an empty grid — the same rule
    :func:`list_clip_art` follows.
    """
    result = await db.execute(
        select(DesignTemplate)
        .join(DesignTemplate.stole_base)
        .join(StoleBase.colour)
        .join(StoleBase.style)
        .where(
            DesignTemplate.is_active.is_(True),
            StoleBase.is_active.is_(True),
            StoleColour.is_active.is_(True),
            StoleStyle.is_active.is_(True),
        )
        .order_by(DesignTemplate.sort_order, DesignTemplate.name_en)
    )
    offerable = [
        row for row in result.scalars().all() if row.method.value in row.stole_base.allowed_methods
    ]

    categories = sorted({row.category for row in offerable})
    items = [row for row in offerable if category is None or row.category == category]
    return TemplateListOut(
        items=[_template_out(row, locale) for row in items],
        categories=categories,
        locale=locale,
    )
