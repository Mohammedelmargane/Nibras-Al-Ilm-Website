"""Vinyl cut files + weeding guide — the second §6 output family (SPEC §6, Rules 1/4).

A vinyl job is not one file. The cutter cuts **one sheet per colour**, the operator weeds each sheet
(pulls away everything that is not the design), and then presses the layers onto the stole in order.
§6 asks for exactly that set:

* **One SVG cut file per distinct colour**, containing only that colour's paths, at true size on the
  sheet, as **closed vector outlines** — a cutter cannot interpret a text object, and the glyphs
  already arrived outlined from T5/T6 (Rule 1).
* **A small registration-mark set on each file**, so a multi-layer design can be aligned. The marks
  are stamped in *sheet* coordinates after mirroring, so every colour's marks land at **identical
  absolute positions** — that identity is the entire point: the operator lines the layers up by
  them.
* **A weeding guide** showing all colours composited with the layering order for the press operator.

**Mirroring (phase-4 T8 decision).** The cut files are **mirrored on X** by default: this shop
presses *heat-transfer* vinyl, which is cut in mirror image and applied face-down, so cutting one
unmirrored ruins the material. The flag is a ``Setting`` row (Rule 4) — a shop switching to
adhesive vinyl turns it off without a deploy. The **weeding guide is never mirrored**: it is the
operator's picture of the finished stole, not something the cutter consumes.

**The guide's legend is deliberately language-neutral** — a colour swatch, the press-order numeral
and the hex code. Nothing on it needs translating, so nothing on it can be half-translated; the
bilingual operator copy lives on T9's job sheet, which §6 names as the text-heavy document. The
numerals are still **shaped to outlines** through the T5 stack, so Rule 1 holds for the pipeline's
own labels exactly as it does for the customer's text.

Rendering is a pure function of a T6 :class:`~app.services.render.scene.Scene` plus a resolved
profile; only :func:`load_vinyl_profile` touches the database, and storing the artefacts is T10's
job.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cairosvg
from fontTools.misc.transform import Transform

from app.services.render.fonts import ResolvedFont
from app.services.render.scene import Scene, ScenePath
from app.services.render.settings import load_setting_values, to_bool, to_float
from app.services.render.shaping import shape_text

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# --- Setting keys (Rule 4 — press/cutter parameters are DB rows, seeded with these defaults) -----

MIRROR_CUT_SETTING = "production.vinyl.mirror_cut"
MARK_SIZE_SETTING = "production.vinyl.registration_mark_size_mm"
MARK_INSET_SETTING = "production.vinyl.registration_mark_inset_mm"

DEFAULT_MIRROR_CUT = True
DEFAULT_MARK_SIZE_MM = 6.0
DEFAULT_MARK_INSET_MM = 5.0

# ``ScenePath.object_index`` for geometry the pipeline adds rather than the customer: registration
# marks and the guide's legend. Design objects are indexed from 0, so -1 never collides.
PRODUCTION_CHROME = -1

# Weeding-guide legend layout, in mm. Document chrome, not business rules (Rule 4 governs colours,
# methods and prices) — the same standing as the editor's print-area guide stroke.
LEGEND_TOP_PAD_MM = 12.0
LEGEND_ROW_MM = 14.0
LEGEND_BOTTOM_PAD_MM = 4.0
LEGEND_MARGIN_MM = 10.0
LEGEND_SWATCH_MM = 10.0
LEGEND_LABEL_SIZE_MM = 6.0
LEGEND_HEADING_SIZE_MM = 6.0
LEGEND_HEADING = "LAYERING ORDER"
LEGEND_INK = "#000000"


@dataclass(frozen=True)
class VinylProfile:
    """Cutter-specific render parameters, all sourced from ``Setting`` rows (Rule 4)."""

    mirror_cut: bool = DEFAULT_MIRROR_CUT
    mark_size_mm: float = DEFAULT_MARK_SIZE_MM
    mark_inset_mm: float = DEFAULT_MARK_INSET_MM


@dataclass(frozen=True)
class VinylCutFile:
    """One colour's cut sheet — what a single roll of vinyl gets cut from."""

    color: str  # the vinyl colour, as validated against the VinylColor rows at order time
    layer_index: int  # 1-based press order: the design's stacking order, bottom layer first
    svg: str


async def load_vinyl_profile(db: AsyncSession) -> VinylProfile:
    """Read the mirror flag + registration-mark geometry from ``Setting`` rows (§6, Rule 4).

    A missing or malformed row falls back to its default rather than raising: a typo must not take
    the production pipeline down, and the defaults are the safe heat-transfer settings.
    """
    values = await load_setting_values(
        db, (MIRROR_CUT_SETTING, MARK_SIZE_SETTING, MARK_INSET_SETTING)
    )
    return VinylProfile(
        mirror_cut=to_bool(values.get(MIRROR_CUT_SETTING), DEFAULT_MIRROR_CUT),
        mark_size_mm=to_float(values.get(MARK_SIZE_SETTING), DEFAULT_MARK_SIZE_MM),
        mark_inset_mm=to_float(values.get(MARK_INSET_SETTING), DEFAULT_MARK_INSET_MM),
    )


# --- Registration marks -------------------------------------------------------------------------


def _plus_path(center_x: float, center_y: float, size_mm: float) -> str:
    """A closed plus-shaped outline centred on the point — one registration mark.

    A cutter cuts every path in the file, so a mark has to be a closed outline like the design
    itself; a cross of open strokes would not cut. The arms are ``size/3`` wide.
    """
    arm = size_mm / 2
    half = size_mm / 6
    points = [
        (center_x - half, center_y - arm),
        (center_x + half, center_y - arm),
        (center_x + half, center_y - half),
        (center_x + arm, center_y - half),
        (center_x + arm, center_y + half),
        (center_x + half, center_y + half),
        (center_x + half, center_y + arm),
        (center_x - half, center_y + arm),
        (center_x - half, center_y + half),
        (center_x - arm, center_y + half),
        (center_x - arm, center_y - half),
        (center_x - half, center_y - half),
    ]
    head = f"M{points[0][0]:g} {points[0][1]:g}"
    rest = " ".join(f"L{x:g} {y:g}" for x, y in points[1:])
    return f"{head} {rest} Z"


def _registration_marks(
    width_mm: float, height_mm: float, fill: str, *, profile: VinylProfile
) -> list[ScenePath]:
    """Four corner marks, each inset from its edges by the configured margin (§6, Q10).

    Positioned in **sheet** coordinates — never mirrored with the design — so the set is identical
    on every colour's file and the operator can stack the layers by it.
    """
    size = profile.mark_size_mm
    inset = profile.mark_inset_mm
    offset = inset + size / 2
    centers = (
        (offset, offset),
        (width_mm - offset, offset),
        (offset, height_mm - offset),
        (width_mm - offset, height_mm - offset),
    )
    # A plus is two overlapping bars: 2·(2·half × 2·arm) minus the double-counted centre square.
    arm, half = size / 2, size / 6
    area = 2 * (2 * half * 2 * arm) - (2 * half) ** 2
    return [
        ScenePath(
            path_d=_plus_path(center_x, center_y, size),
            fill=fill,
            object_index=PRODUCTION_CHROME,
            text="",
            area_mm2=area,
        )
        for center_x, center_y in centers
    ]


# --- Cut files ----------------------------------------------------------------------------------


def vinyl_cut_scene(scene: Scene, color: str, *, profile: VinylProfile) -> Scene:
    """One colour's sheet: only that colour's paths, mirrored if configured, plus the marks."""
    sheet = scene.subset_by_color(color)
    if profile.mirror_cut:
        # Heat-transfer vinyl is cut in mirror image and pressed face-down: x → width - x.
        sheet = sheet.transformed(Transform().translate(scene.width_mm, 0.0).scale(-1.0, 1.0))
    marks = _registration_marks(scene.width_mm, scene.height_mm, color, profile=profile)
    return Scene(
        width_mm=sheet.width_mm,
        height_mm=sheet.height_mm,
        paths=sheet.paths + tuple(marks),
    )


def render_vinyl_cut_files(scene: Scene, *, profile: VinylProfile) -> tuple[VinylCutFile, ...]:
    """One SVG cut file per distinct colour, in press order (§6).

    ``layer_index`` is 1-based and follows the design's stacking order, so layer 1 is pressed first
    and ends up underneath. The colours come from the design's own fills — already validated against
    the ``VinylColor`` rows at order time — so no colour is named in code (Rule 4).
    """
    return tuple(
        VinylCutFile(
            color=color,
            layer_index=index,
            svg=vinyl_cut_scene(scene, color, profile=profile).to_svg(),
        )
        for index, color in enumerate(scene.colors(), start=1)
    )


# --- Weeding guide ------------------------------------------------------------------------------


def _rect_path(left: float, top: float, width: float, height: float) -> str:
    right, bottom = left + width, top + height
    return f"M{left:g} {top:g} L{right:g} {top:g} L{right:g} {bottom:g} L{left:g} {bottom:g} Z"


def _label_paths(
    text: str,
    label_font: ResolvedFont,
    *,
    left_mm: float,
    baseline_mm: float,
    size_mm: float,
    fill: str = LEGEND_INK,
) -> list[ScenePath]:
    """A legend label as glyph outlines — the pipeline's own text obeys Rule 1 too."""
    shaped = shape_text(text, label_font, font_size_mm=size_mm, direction="ltr")
    if not shaped.path_d:
        return []
    placed = Scene(
        width_mm=0.0,
        height_mm=0.0,
        paths=(
            ScenePath(
                path_d=shaped.path_d,
                fill=fill,
                object_index=PRODUCTION_CHROME,
                text=text,
                area_mm2=shaped.extent.area_mm2,
            ),
        ),
    ).transformed(Transform().translate(left_mm, baseline_mm))
    return list(placed.paths)


def weeding_guide_scene(
    scene: Scene,
    *,
    label_font: ResolvedFont,
    background_hex: str | None = None,
) -> Scene:
    """The composited guide: every colour as it will look, plus a numbered legend (§6).

    Not mirrored — this sheet is the operator's picture of the finished stole. ``background_hex``
    (the stole's own colour) paints the design area so a white layer on a dark stole is actually
    visible; without it a white-on-white guide would show nothing.
    """
    colors = scene.colors()
    band_mm = LEGEND_TOP_PAD_MM + LEGEND_ROW_MM * len(colors) + LEGEND_BOTTOM_PAD_MM
    page_height = scene.height_mm + band_mm

    backdrop: list[ScenePath] = []
    if background_hex:
        backdrop.append(
            ScenePath(
                path_d=_rect_path(0.0, 0.0, scene.width_mm, scene.height_mm),
                fill=background_hex.lower(),
                object_index=PRODUCTION_CHROME,
                text="",
                area_mm2=scene.width_mm * scene.height_mm,
            )
        )

    legend: list[ScenePath] = _label_paths(
        LEGEND_HEADING,
        label_font,
        left_mm=LEGEND_MARGIN_MM,
        baseline_mm=scene.height_mm + LEGEND_HEADING_SIZE_MM + 2.0,
        size_mm=LEGEND_HEADING_SIZE_MM,
    )
    for index, color in enumerate(colors):
        row_top = scene.height_mm + LEGEND_TOP_PAD_MM + index * LEGEND_ROW_MM
        # A dark plate behind the swatch, so a white or pale vinyl still reads as a swatch.
        legend.append(
            ScenePath(
                path_d=_rect_path(
                    LEGEND_MARGIN_MM - 0.5,
                    row_top - 0.5,
                    LEGEND_SWATCH_MM + 1.0,
                    LEGEND_SWATCH_MM + 1.0,
                ),
                fill=LEGEND_INK,
                object_index=PRODUCTION_CHROME,
                text="",
                area_mm2=(LEGEND_SWATCH_MM + 1.0) ** 2,
            )
        )
        legend.append(
            ScenePath(
                path_d=_rect_path(LEGEND_MARGIN_MM, row_top, LEGEND_SWATCH_MM, LEGEND_SWATCH_MM),
                fill=color,
                object_index=PRODUCTION_CHROME,
                text="",
                area_mm2=LEGEND_SWATCH_MM**2,
            )
        )
        legend.extend(
            _label_paths(
                f"{index + 1}   {color}",
                label_font,
                left_mm=LEGEND_MARGIN_MM + LEGEND_SWATCH_MM + 6.0,
                baseline_mm=row_top + LEGEND_SWATCH_MM - 2.0,
                size_mm=LEGEND_LABEL_SIZE_MM,
            )
        )

    return Scene(
        width_mm=scene.width_mm,
        height_mm=page_height,
        paths=tuple(backdrop) + scene.paths + tuple(legend),
    )


def render_weeding_guide_pdf(
    scene: Scene,
    *,
    profile: VinylProfile,
    label_font: ResolvedFont,
    background_hex: str | None = None,
) -> bytes:
    """Render the §6 ``weeding_guide.pdf``: all colours composited + the press layering order.

    ``profile`` is accepted for symmetry with the cut files and to keep the call site uniform; the
    guide deliberately ignores the mirror flag, because it is a reading aid rather than cutter
    input.
    """
    svg = weeding_guide_scene(scene, label_font=label_font, background_hex=background_hex).to_svg()
    return cairosvg.svg2pdf(bytestring=svg.encode("utf-8"))
