"""Configurator inventory read service (SPEC §5.1, §5.7, §12) — web-agnostic; routers stay thin.

Runs the async ORM queries over the T1 configurator inventory (``StoleBase`` / ``VinylColor`` /
``DesignFont``), resolves bilingual fields for the requested locale with graceful fallback
(SPEC §12), and returns the public Pydantic schemas. This is a **pure read** over DB rows — the
data-driven §5.1 rule engine's inputs — so adding a stole colour changes the API response with
no code change (Rule 4 / §15). No pricing math (Rule 2); money is passed through as integer
dirham. Only active rows are exposed (``is_active`` is the soft-delete flag, like the catalogue).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.configurator import DesignFont, StoleBase, VinylColor
from app.schemas.catalogue import Locale
from app.schemas.configurator import (
    FontOut,
    StoleListOut,
    StoleOut,
    VinylColorListOut,
    VinylColorOut,
)
from app.services.pricing import resolve_currency


def _pick(ar: str | None, en: str | None, locale: str) -> str | None:
    """Resolve a bilingual pair for ``locale`` with fallback to the other locale (SPEC §12)."""
    primary, secondary = (ar, en) if locale == "ar" else (en, ar)
    return primary if primary else secondary


def _stole_out(stole: StoleBase, locale: str) -> StoleOut:
    return StoleOut(
        id=stole.id,
        name=_pick(stole.name_ar, stole.name_en, locale) or "",
        hex=stole.hex,
        fabric_type=stole.fabric_type,
        allowed_methods=list(stole.allowed_methods),
        print_area_width_mm=stole.print_area_width_mm,
        print_area_height_mm=stole.print_area_height_mm,
        base_price=stole.base_price,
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
    """Active stole bases with their ``allowed_methods``, print-area dims and base price."""
    result = await db.execute(
        select(StoleBase).where(StoleBase.is_active.is_(True)).order_by(StoleBase.id)
    )
    stoles = result.scalars().all()
    return StoleListOut(
        stoles=[_stole_out(s, locale) for s in stoles],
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


async def list_fonts(db: AsyncSession, *, supports_arabic: bool | None = None) -> list[FontOut]:
    """Active design fonts, optionally filtered by ``supports_arabic`` (SPEC §5.7)."""
    stmt = select(DesignFont).where(DesignFont.is_active.is_(True))
    if supports_arabic is not None:
        stmt = stmt.where(DesignFont.supports_arabic.is_(supports_arabic))
    result = await db.execute(stmt.order_by(DesignFont.family_name))
    return [_font_out(f) for f in result.scalars().all()]
