"""Design validator — the Rule-3 server authority (SPEC §13.1, §5.8, §5.1) — web-agnostic.

**Never trust the design payload.** On the quote path (T5), and again at cart-add and checkout
(T6), a customer design is re-validated here against the database before it is priced or accepted:
**every object is a kind the platform can manufacture**, the stole exists and is active, the method
is in that stole's ``allowed_methods``, every vinyl colour used exists and is in stock, every font
is a real ``DesignFont``, the distinct-colour count is within the configurable cap, every object
lies within the print area, and the §5.8 Arabic text constraints hold. The first failure raises a
specific ``DesignValidationError`` code — never a silent correction (§13.1).

**The object-type check is what keeps this validator and the production renderer in agreement.**
Both read :data:`~app.core.fabric.SUPPORTED_OBJECT_TYPES`, so this module cannot accept a design
that :func:`~app.services.render.scene.build_scene` would later refuse — which would mean an order
quoted, paid for and frozen, failing only when the shop tries to render its files (Phase-5 T1).

**Bounds are recomputed server-side (§13.1 / §5.8 item 5), never taken from client-supplied widths**
— Fabric's own bounding box is wrong for Arabic ligatures, so trusting it would let out-of-bounds
designs through. Phase 3 uses a *conservative estimate* from the object's ``fontSize`` and character
count with an over-estimate margin for Arabic (Q3); the harfbuzz-exact bounds and the proof-approval
reconciliation land with the Phase-4 production pipeline (§6). This module only *reads*
``canvas_json`` for geometry — it renders nothing (Rule 1).

Every rule value comes from a DB row (Rule 4): the stole's ``allowed_methods``, the vinyl stock, the
font table, and the ``configurator.max_vinyl_colors`` Setting — no hardcoded colours/methods/caps.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.arabic import contains_arabic
from app.core.fabric import SUPPORTED_OBJECT_TYPES, fnum, is_text, object_type
from app.models.configurator import DesignFont, PrintMethod, StoleBase, VinylColor
from app.models.setting import Setting

# --- Error codes (machine keys the client localizes; no user-facing literals) ------------------

UNSUPPORTED_OBJECT = "design.unsupported_object"
STOLE_NOT_FOUND = "design.stole_not_found"
STOLE_INACTIVE = "design.stole_inactive"
METHOD_NOT_ALLOWED = "design.method_not_allowed"
FONT_NOT_FOUND = "design.font_not_found"
OBJECT_OUT_OF_BOUNDS = "design.object_out_of_bounds"
ARABIC_PER_CHAR_STYLES = "design.arabic_per_char_styles"
ARABIC_CHAR_SPACING = "design.arabic_char_spacing"
ARABIC_JUSTIFY = "design.arabic_justify"
ARABIC_CURVED = "design.arabic_curved"
VINYL_COLOR_NOT_FOUND = "design.vinyl_color_not_found"
VINYL_COLOR_OUT_OF_STOCK = "design.vinyl_color_out_of_stock"
TOO_MANY_COLORS = "design.too_many_colors"

# The Setting that caps distinct vinyl colours per design (Q8, Rule 4). Default when the row is
# absent, matching the seed.
MAX_VINYL_COLORS_SETTING = "configurator.max_vinyl_colors"
_DEFAULT_MAX_VINYL_COLORS = 4

# Conservative text-extent estimate factors (Q3). Deliberate over-estimates so an honest client's
# in-bounds design passes while a dishonest one can't slip a glyph past the platen edge; harfbuzz
# gives the exact metrics in Phase 4.
_ADVANCE_FACTOR = 0.7  # per-character advance as a fraction of font size
_LINE_HEIGHT_FACTOR = 1.4  # line box height as a fraction of font size
_ARABIC_WIDTH_MARGIN = 1.3  # extra width headroom for Arabic shaping/ligatures (§5.8 item 5)


class DesignValidationError(Exception):
    """A design failed server-side validation; ``code`` is the machine error key (§13.1)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class ValidatedDesign:
    """The pricing-relevant snapshot a validated design yields (fed straight to the PricingService).

    ``press_pass_prices`` holds one ``VinylColor.price_per_press`` per **distinct** vinyl colour
    used (empty for sublimation) — the §4 ``press_pass_cost`` is their sum and the colour count is
    their length.
    """

    stole_base_id: int
    base_price: int
    method: str
    press_pass_prices: list[int]


def _estimate_extent(obj: dict) -> tuple[float, float]:
    """Conservative (width, height) of an object in mm, recomputed — not client-trusted (§13.1)."""
    text = str(obj.get("text", "") or "")
    font_size = fnum(obj, "fontSize", 0.0)
    scale_x = fnum(obj, "scaleX", 1.0)
    scale_y = fnum(obj, "scaleY", 1.0)

    if is_text(obj) and font_size > 0:
        text_lines = text.split("\n") or [""]
        longest = max((len(line) for line in text_lines), default=0) or 1
        width = longest * font_size * _ADVANCE_FACTOR
        if contains_arabic(text):
            width *= _ARABIC_WIDTH_MARGIN
        height = max(len(text_lines), 1) * font_size * _LINE_HEIGHT_FACTOR
        return width * abs(scale_x), height * abs(scale_y)

    # Non-text objects have no shaped metrics; fall back to the declared box (Phase 3 is text-only,
    # so this is defensive). Still scaled, never a print file (Rule 1).
    return fnum(obj, "width") * abs(scale_x), fnum(obj, "height") * abs(scale_y)


def _rotated_aabb(
    width: float, height: float, angle_deg: float
) -> tuple[float, float, float, float]:
    """Axis-aligned bounds (min_x, min_y, max_x, max_y) of a ``width×height`` box rotated about its
    top-left origin (Fabric's default ``originX/originY``), relative to that origin."""
    theta = math.radians(angle_deg)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    corners = ((0.0, 0.0), (width, 0.0), (0.0, height), (width, height))
    xs = [x * cos_t - y * sin_t for x, y in corners]
    ys = [x * sin_t + y * cos_t for x, y in corners]
    return min(xs), min(ys), max(xs), max(ys)


async def _max_vinyl_colors(db: AsyncSession) -> int:
    raw = await db.scalar(select(Setting.value).where(Setting.key == MAX_VINYL_COLORS_SETTING))
    if raw is None:
        return _DEFAULT_MAX_VINYL_COLORS
    try:
        return int(raw)
    except ValueError:
        return _DEFAULT_MAX_VINYL_COLORS


def _objects(canvas_json: dict) -> list[dict]:
    raw = canvas_json.get("objects") if isinstance(canvas_json, dict) else None
    if not isinstance(raw, list):
        return []
    return [obj for obj in raw if isinstance(obj, dict)]


def _check_object_types(objects: list[dict]) -> None:
    """Reject any object the platform cannot manufacture (§13.1, Rules 1/3).

    The first object check, because everything after it reads properties whose meaning depends on
    the object being a kind we understand — reporting ``font_not_found`` for an object that can
    never reach a print file at all would point the customer at the wrong thing.

    An object with no ``type`` is rejected as well: ``object_type`` yields ``""``, which is not in
    the registry, and an untyped object is exactly as unmanufacturable as an unknown one.
    """
    for obj in objects:
        if object_type(obj) not in SUPPORTED_OBJECT_TYPES:
            raise DesignValidationError(UNSUPPORTED_OBJECT)


def _check_bounds(objects: list[dict], stole: StoleBase) -> None:
    width_mm = stole.print_area_width_mm
    height_mm = stole.print_area_height_mm
    for obj in objects:
        est_w, est_h = _estimate_extent(obj)
        min_x, min_y, max_x, max_y = _rotated_aabb(est_w, est_h, fnum(obj, "angle", 0.0))
        left, top = fnum(obj, "left", 0.0), fnum(obj, "top", 0.0)
        if left + min_x < 0 or top + min_y < 0:
            raise DesignValidationError(OBJECT_OUT_OF_BOUNDS)
        if left + max_x > width_mm or top + max_y > height_mm:
            raise DesignValidationError(OBJECT_OUT_OF_BOUNDS)


def _check_arabic_constraints(objects: list[dict]) -> None:
    """The §5.8 structural rejections for text objects whose content contains Arabic (§13.1)."""
    for obj in objects:
        if not is_text(obj):
            continue
        if not contains_arabic(str(obj.get("text", "") or "")):
            continue
        # Item 1: no per-character styling — Fabric stores it under ``styles`` (empty = uniform).
        styles = obj.get("styles")
        if styles:  # non-empty dict or list
            raise DesignValidationError(ARABIC_PER_CHAR_STYLES)
        # Item 2: charSpacing locked to 0 for Arabic.
        if fnum(obj, "charSpacing", 0.0) != 0:
            raise DesignValidationError(ARABIC_CHAR_SPACING)
        # Item 3: justify disabled for Arabic.
        if str(obj.get("textAlign", "")).lower() == "justify":
            raise DesignValidationError(ARABIC_JUSTIFY)
        # Item 4: curved/arc (text-on-path) disabled for Arabic.
        if obj.get("path"):
            raise DesignValidationError(ARABIC_CURVED)


async def _check_fonts(db: AsyncSession, objects: list[dict]) -> None:
    families = {
        str(obj.get("fontFamily")) for obj in objects if is_text(obj) and obj.get("fontFamily")
    }
    if not families:
        return
    rows = await db.execute(
        select(DesignFont.family_name).where(
            DesignFont.family_name.in_(families), DesignFont.is_active.is_(True)
        )
    )
    known = set(rows.scalars().all())
    missing = families - known
    if missing:
        raise DesignValidationError(FONT_NOT_FOUND)


async def _check_vinyl_colors(db: AsyncSession, objects: list[dict]) -> list[int]:
    """Validate distinct vinyl fills against stock + the cap; return each colour's press price."""
    distinct_hexes: list[str] = []
    seen: set[str] = set()
    for obj in objects:
        fill = obj.get("fill")
        if not isinstance(fill, str) or not fill.startswith("#"):
            continue
        key = fill.lower()
        if key not in seen:
            seen.add(key)
            distinct_hexes.append(fill)

    if not distinct_hexes:
        return []

    rows = await db.execute(select(VinylColor).where(VinylColor.is_active.is_(True)))
    by_hex = {color.hex.lower(): color for color in rows.scalars().all()}

    press_pass_prices: list[int] = []
    for fill in distinct_hexes:
        color = by_hex.get(fill.lower())
        if color is None:
            raise DesignValidationError(VINYL_COLOR_NOT_FOUND)
        if color.stock_length_mm <= 0:
            raise DesignValidationError(VINYL_COLOR_OUT_OF_STOCK)
        press_pass_prices.append(color.price_per_press)

    cap = await _max_vinyl_colors(db)
    if len(distinct_hexes) > cap:
        raise DesignValidationError(TOO_MANY_COLORS)
    return press_pass_prices


async def validate_design(
    db: AsyncSession,
    *,
    stole_base_id: int,
    method: PrintMethod,
    canvas_json: dict,
) -> ValidatedDesign:
    """Re-validate a design against the DB (§13.1) and return its pricing snapshot, or raise.

    Raises :class:`DesignValidationError` with a specific ``design.*`` code on the first failure.
    """
    stole = await db.get(StoleBase, stole_base_id)
    if stole is None:
        raise DesignValidationError(STOLE_NOT_FOUND)
    if not stole.is_active:
        raise DesignValidationError(STOLE_INACTIVE)

    method_value = method.value
    if method_value not in stole.allowed_methods:
        raise DesignValidationError(METHOD_NOT_ALLOWED)

    objects = _objects(canvas_json)
    _check_object_types(objects)
    await _check_fonts(db, objects)
    _check_bounds(objects, stole)
    _check_arabic_constraints(objects)

    press_pass_prices: list[int] = []
    if method_value == PrintMethod.vinyl.value:
        press_pass_prices = await _check_vinyl_colors(db, objects)

    return ValidatedDesign(
        stole_base_id=stole.id,
        base_price=stole.base_price,
        method=method_value,
        press_pass_prices=press_pass_prices,
    )
