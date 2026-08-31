"""The master index PDF — the map from a graduate's name to the folder it prints from (§7 item 6).

§7 item 6 asks the production pipeline to emit ``order/NB-2026-0417/{index}_{name}/…`` **plus a
master index PDF**. That index is the authoritative half of the pair: the folder name is *sanitised*
(phase-6 Q14 — path separators, control characters and Windows reserved names stripped, capped at 40
characters), so it can lose information, while this document carries every graduate's **full,
unsanitised value** beside the folder it ended up in. When the press operator has a stole in hand
and a folder of cut files, this is what says the two belong together.

Built like the proof and the job sheet: an A4 page of glyph outlines (Rule 1) with the same two
mirrored bilingual columns for its headings (Rule 5), from the primitives in
:mod:`app.services.render.document`. Nothing about a name is transliterated — the shop reads Arabic,
and a Latinised roster would be harder to match against the garment, not easier.

**Multi-page by construction.** The row cap is 200 (``personalization.max_rows``), and thirty rows
is an A4 page, so this is the first document in the pipeline that spans pages: rows flow through
:func:`~app.services.render.document.paginate` and the pages merge in
:func:`~app.services.render.document.render_pages`.

**The field key is its own column header.** Keys are constrained to lowercase ASCII precisely so one
can be a folder-name component and a CSV header without escaping (phase-6 Q1), so a table mapping
``name`` to a printed word would be exactly the hardcoded rule Rule 4 forbids. What the shop's
representative typed as the column header in their spreadsheet is what prints here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.services.render.document import (
    A4_HEIGHT_MM,
    A4_WIDTH_MM,
    GAP_MM,
    INK,
    MARGIN_MM,
    MUTED_INK,
    NOTE_SIZE_MM,
    PAPER,
    ROW_MM,
    SWATCH_MM,
    TITLE_SIZE_MM,
    OrderFacts,
    add,
    hairline,
    metadata_row,
    paginate,
    rect,
    render_pages,
    table_cell,
    text_path,
    title_row,
)
from app.services.render.fonts import ResolvedFont
from app.services.render.labels import label
from app.services.render.scene import Scene, ScenePath
from app.services.render.shaping import shape_text

# The text measure, and the two fixed columns carved out of it. A field column takes what is left,
# shared equally — one field (the usual case) gets 120 mm, which no realistic name fills.
TEXT_WIDTH_MM = A4_WIDTH_MM - 2 * MARGIN_MM
FOLDER_COL_MM = 34.0
METHOD_COL_MM = 26.0

# Table rows are tighter than the 8 mm metadata rows: this is a roster, read down a column.
TABLE_ROW_MM = 6.0
CELL_SIZE_MM = 3.6
# A cell shrinks to fit its column rather than overlapping the next one, but never below this — a
# value too small to read is not a rendering, and the shrink exists to keep the table legible.
CELL_FLOOR_MM = 2.0

# Where the table starts on each kind of page, and therefore how many rows each holds.
_FIRST_PAGE_TABLE_TOP_MM = 96.0
_LATER_PAGE_TABLE_TOP_MM = 34.0
_TABLE_BOTTOM_MM = A4_HEIGHT_MM - MARGIN_MM


def _rows_per_page(table_top_mm: float) -> int:
    """How many table rows fit between a page's header and its bottom margin."""
    return max(1, int((_TABLE_BOTTOM_MM - table_top_mm) // TABLE_ROW_MM))


ROWS_FIRST_PAGE = _rows_per_page(_FIRST_PAGE_TABLE_TOP_MM)
ROWS_LATER_PAGE = _rows_per_page(_LATER_PAGE_TABLE_TOP_MM)


@dataclass(frozen=True)
class IndexUnit:
    """One graduate's row: where their files are, and what was printed on their stole.

    ``label`` is the sanitised folder component (``None`` when nothing survived sanitisation, where
    the folder is the zero-padded index alone); ``values`` are the **full** values as the roster
    holds them, which is what makes this document the authoritative mapping (phase-6 Q14).
    """

    unit_index: int
    label: str | None
    values: Mapping[str, str]

    def folder_prefix(self, width: int) -> str:
        """The zero-padded index, with the separator when a label follows it."""
        return f"{self.unit_index:0{width}d}" + ("_" if self.label else "")


def folder_width(units: Sequence[IndexUnit]) -> int:
    """The zero-padding width: the row count's own width, so a listing sorts (phase-6 Q14)."""
    highest = max((unit.unit_index for unit in units), default=1)
    return len(str(max(highest, 1)))


def _column_x(fields: Sequence[str]) -> tuple[list[float], float]:
    """The left edge of each field column, and the width they each get.

    Folder first, method second, then the fields — the fields last so the widest content has the
    rest of the measure, and so a value that still needs shrinking cannot run into another column.
    """
    field_total = TEXT_WIDTH_MM - FOLDER_COL_MM - METHOD_COL_MM
    width = field_total / max(len(fields), 1)
    start = MARGIN_MM + FOLDER_COL_MM + METHOD_COL_MM
    return [start + index * width for index in range(len(fields))], width


def _cell(
    text: str,
    font: ResolvedFont,
    *,
    x_mm: float,
    baseline_mm: float,
    width_mm: float,
    fill: str = INK,
) -> ScenePath | None:
    """One table cell at this document's row size, shrunk to its column width if it must be."""
    return table_cell(
        text,
        font,
        x_mm=x_mm,
        baseline_mm=baseline_mm,
        width_mm=width_mm,
        size_mm=CELL_SIZE_MM,
        floor_mm=CELL_FLOOR_MM,
        fill=fill,
    )


def _header_row(
    fields: Sequence[str],
    font: ResolvedFont,
    *,
    baseline_mm: float,
) -> list[ScenePath]:
    """The table's column headers, repeated on every page so a loose sheet still reads."""
    paths: list[ScenePath] = []
    columns, width = _column_x(fields)
    add(
        paths,
        text_path(
            label("index.folder", "en"),
            font,
            x_mm=MARGIN_MM,
            baseline_mm=baseline_mm,
            size_mm=NOTE_SIZE_MM,
            fill=MUTED_INK,
        ),
    )
    add(
        paths,
        text_path(
            label("index.method", "en"),
            font,
            x_mm=MARGIN_MM + FOLDER_COL_MM,
            baseline_mm=baseline_mm,
            size_mm=NOTE_SIZE_MM,
            fill=MUTED_INK,
        ),
    )
    for key, x_mm in zip(fields, columns, strict=True):
        # The field key itself (Rule 4) — the same string the CSV header and the folder use.
        add(
            paths,
            _cell(key, font, x_mm=x_mm, baseline_mm=baseline_mm, width_mm=width, fill=MUTED_INK),
        )
    paths.append(hairline(baseline_mm + 1.5))
    return paths


def _unit_row(
    unit: IndexUnit,
    fields: Sequence[str],
    *,
    width: int,
    method_ar: str,
    font: ResolvedFont,
    baseline_mm: float,
) -> list[ScenePath]:
    """One graduate: the folder they print from, the method, and every field value in full."""
    paths: list[ScenePath] = []
    columns, column_width = _column_x(fields)

    # The folder cell is **two runs**, never one string. A single harfbuzz run is shaped in one
    # script, so `001_سارة` concatenated would be shaped as Latin and print the Arabic disconnected
    # and reversed — the failure `document.metadata_row` documents at length.
    prefix = unit.folder_prefix(width)
    add(
        paths,
        text_path(
            prefix, font, x_mm=MARGIN_MM, baseline_mm=baseline_mm, size_mm=CELL_SIZE_MM, fill=INK
        ),
    )
    # The label starts where the prefix's own advance ends, so the two read as one folder name.
    x_mm = MARGIN_MM + shape_text(prefix, font, font_size_mm=CELL_SIZE_MM).extent.advance_mm
    if unit.label:
        add(
            paths,
            _cell(
                unit.label,
                font,
                x_mm=x_mm,
                baseline_mm=baseline_mm,
                width_mm=max(FOLDER_COL_MM - (x_mm - MARGIN_MM) - GAP_MM, CELL_FLOOR_MM),
            ),
        )

    add(
        paths,
        _cell(
            method_ar,
            font,
            x_mm=MARGIN_MM + FOLDER_COL_MM,
            baseline_mm=baseline_mm,
            width_mm=METHOD_COL_MM - GAP_MM,
        ),
    )
    for key, column_x in zip(fields, columns, strict=True):
        add(
            paths,
            _cell(
                str(unit.values.get(key, "")),
                font,
                x_mm=column_x,
                baseline_mm=baseline_mm,
                width_mm=column_width - GAP_MM,
            ),
        )
    return paths


def _facts_block(facts: OrderFacts, unit_count: int, font: ResolvedFont) -> list[ScenePath]:
    """The order the roster belongs to — the same frozen facts the proof and job sheet print."""
    paths: list[ScenePath] = []
    top = MARGIN_MM + TITLE_SIZE_MM + 14.0
    rows: tuple[tuple[str, str, str], ...] = (
        ("index.order_number", facts.order_number, facts.order_number),
        ("index.customer", facts.customer_name, facts.customer_name),
        ("index.stole", facts.stole_name_ar, facts.stole_name_en),
        (
            "index.method",
            label(f"method.{facts.method}", "ar"),
            label(f"method.{facts.method}", "en"),
        ),
        ("index.units", str(unit_count), str(unit_count)),
    )
    for index, (key, value_ar, value_en) in enumerate(rows):
        baseline = top + index * ROW_MM
        paths.extend(metadata_row(key, value_ar, value_en, baseline_mm=baseline, font=font))
        if key == "index.stole":
            paths.append(
                rect(
                    A4_WIDTH_MM / 2 - SWATCH_MM / 2,
                    baseline - SWATCH_MM,
                    SWATCH_MM,
                    SWATCH_MM,
                    facts.stole_hex,
                )
            )
    return paths


def build_index_pages(
    *,
    facts: OrderFacts,
    fields: Sequence[str],
    units: Sequence[IndexUnit],
    label_font: ResolvedFont,
) -> list[Scene]:
    """Compose the master index as one A4 :class:`Scene` per page (§7 item 6).

    ``label_font`` must cover Arabic **and** Latin — the seeded Cairo/Amiri/Tajawal do; Roboto is
    Latin-only and would leave every name as missing glyphs.
    """
    width = folder_width(units)
    method_ar = label(f"method.{facts.method}", "ar")
    pages = paginate(units, first=ROWS_FIRST_PAGE, rest=ROWS_LATER_PAGE)

    scenes: list[Scene] = []
    for page_number, page_units in enumerate(pages, start=1):
        paths: list[ScenePath] = [rect(0.0, 0.0, A4_WIDTH_MM, A4_HEIGHT_MM, PAPER)]
        paths.extend(
            title_row(
                "index.title",
                label_font,
                baseline_mm=MARGIN_MM + TITLE_SIZE_MM,
                size_mm=TITLE_SIZE_MM,
            )
        )
        paths.append(hairline(MARGIN_MM + TITLE_SIZE_MM + 4.0))

        if page_number == 1:
            paths.extend(_facts_block(facts, len(units), label_font))
            table_top = _FIRST_PAGE_TABLE_TOP_MM
        else:
            table_top = _LATER_PAGE_TABLE_TOP_MM

        # The page number is Latin, so it is its own centred run, never appended to an Arabic
        # label.
        add(
            paths,
            text_path(
                f"{label('index.page', 'en')} {page_number} / {len(pages)}",
                label_font,
                x_mm=A4_WIDTH_MM / 2,
                baseline_mm=A4_HEIGHT_MM - MARGIN_MM + 4.0,
                size_mm=NOTE_SIZE_MM,
                fill=MUTED_INK,
                anchor="middle",
            ),
        )

        paths.extend(_header_row(fields, label_font, baseline_mm=table_top - 2.0))
        for row_number, unit in enumerate(page_units):
            paths.extend(
                _unit_row(
                    unit,
                    fields,
                    width=width,
                    method_ar=method_ar,
                    font=label_font,
                    baseline_mm=table_top + (row_number + 1) * TABLE_ROW_MM,
                )
            )
        scenes.append(Scene(width_mm=A4_WIDTH_MM, height_mm=A4_HEIGHT_MM, paths=tuple(paths)))
    return scenes


def render_master_index_pdf(
    *,
    facts: OrderFacts,
    fields: Sequence[str],
    units: Sequence[IndexUnit],
    label_font: ResolvedFont,
) -> bytes:
    """Render the §7 item 6 master index as an A4 PDF — outlines only, no embedded font."""
    return render_pages(
        build_index_pages(facts=facts, fields=fields, units=units, label_font=label_font)
    )


__all__ = [
    "IndexUnit",
    "build_index_pages",
    "folder_width",
    "render_master_index_pdf",
]
