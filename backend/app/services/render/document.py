"""Page-layout primitives for the text-bearing production documents (SPEC §6, Rules 1/5).

The weeding guide (T8) and the proof + job sheet (T9) are pages rather than pure machine input:
they carry labels, swatches, rules and a scaled-down view of the design. They are still built the
same way as every other artefact in this pipeline — as a T6
:class:`~app.services.render.scene.Scene` of outline paths — because §6 allows **no output artefact
to contain a live text object**, and that has no carve-out for the pipeline's own words.

That constraint is also what makes the documents *correct*: text placed here is shaped by
:func:`~app.services.render.shaping.shape_text`, the same harfbuzz path that renders the print, so
Arabic joins properly and a right-aligned Arabic line is anchored on its **exact** advance rather
than an estimate. A PDF library's built-in text layer would have neither property — it would emit
isolated, logically-ordered Arabic letterforms, which is the failure ADR-001 exists to prevent.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import cairosvg
from fontTools.misc.transform import Transform
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path
from pypdf import PdfReader, PdfWriter

from app.services.render.fonts import ResolvedFont
from app.services.render.labels import label
from app.services.render.scene import Scene, ScenePath
from app.services.render.shaping import shape_text

# ISO A4 portrait, in mm — the page every operator and customer document is printed on.
A4_WIDTH_MM = 210.0
A4_HEIGHT_MM = 297.0

# ``ScenePath.object_index`` for geometry the pipeline adds rather than the customer: registration
# marks, labels, rules, swatches. Design objects are indexed from 0, so -1 never collides.
PRODUCTION_CHROME = -1

Anchor = Literal["start", "end", "middle"]


@dataclass(frozen=True)
class OrderFacts:
    """The frozen order facts both documents print (§6's proof field list).

    Built by the caller (T10) from the ``Order`` row and the ``OrderItem.product_snapshot`` frozen
    at checkout — never from a live ``StoleBase``/``Design`` row (Rule 3). The stole carries both
    names so each language column can print its own (§12).
    """

    order_number: str
    customer_name: str
    stole_name_ar: str
    stole_name_en: str
    stole_hex: str
    method: str  # the PrintMethod value; its label is looked up per locale (Rule 4)
    quantity: int

    def stole_name(self, locale: str) -> str:
        return self.stole_name_ar if locale == "ar" else self.stole_name_en


def rect_path(left: float, top: float, width: float, height: float) -> str:
    """A closed axis-aligned rectangle as an SVG path (swatches, rules, plates, backdrops)."""
    right, bottom = left + width, top + height
    return f"M{left:g} {top:g} L{right:g} {top:g} L{right:g} {bottom:g} L{left:g} {bottom:g} Z"


def rect(
    left: float,
    top: float,
    width: float,
    height: float,
    fill: str,
    *,
    text: str = "",
) -> ScenePath:
    """A filled rectangle as a chrome :class:`ScenePath`."""
    return ScenePath(
        path_d=rect_path(left, top, width, height),
        fill=fill.lower(),
        object_index=PRODUCTION_CHROME,
        text=text,
        area_mm2=width * height,
    )


def text_path(
    text: str,
    font: ResolvedFont,
    *,
    x_mm: float,
    baseline_mm: float,
    size_mm: float,
    fill: str,
    anchor: Anchor = "start",
) -> ScenePath | None:
    """One line of document text, shaped to outlines and placed (``None`` when nothing inks).

    ``anchor`` positions the run against ``x_mm`` using its **harfbuzz advance**: ``"start"`` puts
    the run's left edge there, ``"end"`` its right edge, ``"middle"`` its centre. ``"end"`` is what
    makes an Arabic line sit flush to a right margin — measured, not estimated (§5.8 item 5).

    The font must cover the string's script: the seeded Cairo/Amiri/Tajawal cover Arabic *and*
    Latin, Roboto is Latin-only.
    """
    shaped = shape_text(text, font, font_size_mm=size_mm)
    if not shaped.path_d:
        return None
    offsets = {
        "start": 0.0,
        "end": -shaped.extent.advance_mm,
        "middle": -shaped.extent.advance_mm / 2,
    }
    placed = Scene(
        width_mm=0.0,
        height_mm=0.0,
        paths=(
            ScenePath(
                path_d=shaped.path_d,
                fill=fill.lower(),
                object_index=PRODUCTION_CHROME,
                text=text,
                area_mm2=shaped.extent.area_mm2,
            ),
        ),
    ).transformed(Transform().translate(x_mm + offsets[anchor], baseline_mm))
    return placed.paths[0]


def fit_paths(
    scene: Scene,
    *,
    left: float,
    top: float,
    width: float,
    height: float,
) -> tuple[float, Scene]:
    """Scale a design into a preview box, preserving aspect; returns ``(scale, placed scene)``.

    A stole's print area is 250 × 1600 mm and a page is 210 × 297 mm, so a document can only ever
    show the design *reduced*. The scale factor is returned so the caller can print what the
    reduction is — a mockup that does not say it is not to scale invites someone to measure it.

    A **scene** rather than a path list, because a design can carry a customer image (§5.7, Phase-5
    T10) and the proof has to show it — the proof is what the customer approves at the §8 gate, and
    approving a mockup with the photograph missing would approve the wrong thing.
    """
    if scene.width_mm <= 0 or scene.height_mm <= 0:
        return 1.0, Scene(width_mm=scene.width_mm, height_mm=scene.height_mm, paths=())
    scale = min(width / scene.width_mm, height / scene.height_mm)
    offset_x = left + (width - scene.width_mm * scale) / 2
    offset_y = top + (height - scene.height_mm * scale) / 2
    return scale, scene.transformed(Transform().translate(offset_x, offset_y).scale(scale, scale))


# --- Shared page kit ----------------------------------------------------------------------------
# Geometry in mm and document ink for the two operator/customer pages. Layout chrome, not business
# rules — Rule 4 governs the colours, methods and prices that come from DB rows, not the weight of a
# hairline on a form.
MARGIN_MM = 15.0
INK = "#111111"
MUTED_INK = "#555555"
RULE_INK = "#999999"
PAPER = "#ffffff"

TITLE_SIZE_MM = 7.0
LABEL_SIZE_MM = 4.2
NOTE_SIZE_MM = 3.4
ROW_MM = 8.0
SWATCH_MM = 4.0
GAP_MM = 3.0

# (locale, x, anchor) for the two mirrored columns: each language reads outward from its own margin,
# which is what makes the page bilingual rather than English with Arabic bolted on (Rule 5).
COLUMNS: tuple[tuple[str, float, Anchor], ...] = (
    ("en", MARGIN_MM, "start"),
    ("ar", A4_WIDTH_MM - MARGIN_MM, "end"),
)


def bounds(path: ScenePath) -> tuple[float, float, float, float]:
    """The placed path's bbox — used to flow an RTL row leftwards from its label."""
    pen = BoundsPen(None)
    parse_path(path.path_d, pen)
    return pen.bounds or (0.0, 0.0, 0.0, 0.0)


def hairline(top_mm: float) -> ScenePath:
    """A separator rule across the text column."""
    return rect(MARGIN_MM, top_mm, A4_WIDTH_MM - 2 * MARGIN_MM, 0.3, RULE_INK)


def add(paths: list[ScenePath], placed: ScenePath | None) -> None:
    """Append a placed run, skipping one that inked nothing (an empty or space-only string)."""
    if placed is not None:
        paths.append(placed)


def title_row(
    key: str,
    font: ResolvedFont,
    *,
    baseline_mm: float,
    size_mm: float,
    fill: str = INK,
) -> list[ScenePath]:
    """One bilingual heading: English from the left margin, Arabic from the right."""
    paths: list[ScenePath] = []
    for locale, x_mm, anchor in COLUMNS:
        add(
            paths,
            text_path(
                label(key, locale),
                font,
                x_mm=x_mm,
                baseline_mm=baseline_mm,
                size_mm=size_mm,
                fill=fill,
                anchor=anchor,
            ),
        )
    return paths


def metadata_row(
    key: str,
    value_ar: str,
    value_en: str,
    *,
    baseline_mm: float,
    font: ResolvedFont,
    size_mm: float = LABEL_SIZE_MM,
    fill: str = INK,
) -> list[ScenePath]:
    """One label/value row: English reading outward from the left, Arabic from the right.

    The Arabic label and its value are placed as **separate runs**. A single harfbuzz run is shaped
    in one direction *and in one script*, so an Arabic label concatenated with a Latin value would
    be shaped as Latin — no joining, logical order — which is the disconnected, reversed rendering
    ADR-001 forbids. Splitting them is what a bidi engine would do, and it keeps every run
    single-script. **Every bilingual line on these pages must be built this way**; concatenating a
    measurement or an order number onto an Arabic label is the one mistake this layout can make.
    """
    paths: list[ScenePath] = []
    add(
        paths,
        text_path(
            f"{label(key, 'en')}: {value_en}",
            font,
            x_mm=MARGIN_MM,
            baseline_mm=baseline_mm,
            size_mm=size_mm,
            fill=fill,
        ),
    )

    right = A4_WIDTH_MM - MARGIN_MM
    arabic_label = text_path(
        f"{label(key, 'ar')}:",
        font,
        x_mm=right,
        baseline_mm=baseline_mm,
        size_mm=size_mm,
        fill=fill,
        anchor="end",
    )
    if arabic_label is not None:
        paths.append(arabic_label)
        right = bounds(arabic_label)[0] - GAP_MM
    add(
        paths,
        text_path(
            value_ar,
            font,
            x_mm=right,
            baseline_mm=baseline_mm,
            size_mm=size_mm,
            fill=fill,
            anchor="end",
        ),
    )
    return paths


def paginate[Row](rows: Sequence[Row], *, first: int, rest: int) -> list[list[Row]]:
    """Split ``rows`` across pages.

    ``first`` fit under page 1's header, ``rest`` on each continuation page.

    Page 1 of a document carries a title and a facts block, so it holds fewer rows than the
    continuation pages behind it. An empty ``rows`` still yields one (empty) page — a document with
    no rows is a document, and returning no pages would produce a zero-page PDF.
    """
    if first < 1 or rest < 1:
        raise ValueError("a page must hold at least one row")
    if not rows:
        return [[]]
    pages = [list(rows[:first])]
    remaining = rows[first:]
    for start in range(0, len(remaining), rest):
        pages.append(list(remaining[start : start + rest]))
    return pages


def fit_size_mm(
    text: str,
    font: ResolvedFont,
    *,
    width_mm: float,
    size_mm: float,
    floor_mm: float,
) -> float:
    """The largest size at or below ``size_mm`` whose shaped advance fits ``width_mm``, floored.

    A table cell whose value is measured rather than guessed: the advance comes from harfbuzz, so a
    lam-alef ligature is not counted as two glyphs' width (§5.8 item 5). Shrink-only, never grow —
    the same rule phase-6 Q10 applies to the garment, applied to a column so a long name cannot
    overlap its neighbour. It is deliberately **not** a truncation: phase-6 Q14 makes the master
    index the carrier of the full, unsanitised value, so the text always survives whole.
    """
    advance = shape_text(text, font, font_size_mm=size_mm).extent.advance_mm
    if advance <= width_mm or advance <= 0:
        return size_mm
    return max(floor_mm, size_mm * width_mm / advance)


def table_cell(
    text: str,
    font: ResolvedFont,
    *,
    x_mm: float,
    baseline_mm: float,
    width_mm: float,
    size_mm: float,
    floor_mm: float,
    fill: str = INK,
) -> ScenePath | None:
    """One cell of a roster table: placed at ``x_mm``, shrunk to ``width_mm`` if it needs to be.

    The shared row primitive behind the §7 master index and a class order's proof. Unlike
    :func:`metadata_row` it is one run in one column, so the caller is responsible for keeping each
    cell single-script — a value and its label never share one.
    """
    if not text.strip():
        return None
    fitted = fit_size_mm(text, font, width_mm=width_mm, size_mm=size_mm, floor_mm=floor_mm)
    return text_path(text, font, x_mm=x_mm, baseline_mm=baseline_mm, size_mm=fitted, fill=fill)


def render_pages(pages: Sequence[Scene]) -> bytes:
    """Render one :class:`Scene` per page into a single PDF.

    ``cairosvg.svg2pdf`` emits exactly one page per SVG, so anything longer than a page — the §7
    master index, a class order's proof — is rendered page by page and merged here. This is the only
    place in the pipeline that assembles a multi-page document; every renderer still produces the
    same outline-only :class:`Scene` it always did, and a one-page document passes a one-element
    sequence and comes out byte-identical to a direct ``svg2pdf`` call.
    """
    if not pages:
        raise ValueError("a document needs at least one page")
    first = cairosvg.svg2pdf(bytestring=pages[0].to_svg().encode("utf-8"))
    if len(pages) == 1:
        return first

    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(first)))
    for page in pages[1:]:
        rendered = cairosvg.svg2pdf(bytestring=page.to_svg().encode("utf-8"))
        writer.append(PdfReader(io.BytesIO(rendered)))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def merge_pdfs(documents: Sequence[bytes]) -> bytes:
    """Concatenate already-rendered PDFs into one, preserving order.

    The byte-level twin of :func:`render_pages`, for the caller that has finished PDFs rather than
    :class:`Scene`s — the §8 proof, which is assembled from **one rendered proof per panel** so the
    customer approves every side of the stole in a single document. A one-element sequence is
    returned untouched, so a single-panel stole's proof is byte-identical to the unmerged render.
    """
    if not documents:
        raise ValueError("a document needs at least one page")
    if len(documents) == 1:
        return documents[0]

    writer = PdfWriter()
    for document in documents:
        writer.append(PdfReader(io.BytesIO(document)))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def design_text_lines(scene: Scene) -> list[str]:
    """The design's own text lines — §6's per-unit personalisation list."""
    return [path.text for path in scene.paths if path.object_index >= 0 and path.text.strip()]


def mockup_paths(
    scene: Scene,
    background_hex: str,
    *,
    top_mm: float,
    height_mm: float,
) -> tuple[float, Scene]:
    """The design composited over the stole's colour and reduced to fit the page width.

    Returns the reduced **scene**: its ``paths`` go into the page's path list and its ``images``
    into the page's image tuple, so a customer photograph reaches the proof (§5.7, Phase-5 T10).
    """
    composed = Scene(
        width_mm=scene.width_mm,
        height_mm=scene.height_mm,
        paths=(rect(0.0, 0.0, scene.width_mm, scene.height_mm, background_hex),) + scene.paths,
        images=scene.images,
    )
    return fit_paths(
        composed,
        left=MARGIN_MM,
        top=top_mm,
        width=A4_WIDTH_MM - 2 * MARGIN_MM,
        height=height_mm,
    )
