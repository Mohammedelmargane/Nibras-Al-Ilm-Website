"""The customer proof PDF — the artefact the §8 approval gate turns on (SPEC §6, §5.5, Rules 1/5).

§6 requires a proof showing the composed mockup plus the order number, customer name, stole colour,
method, quantity and the per-unit personalisation list. §5.5 gives it a second job: because the
proof comes out of *this* pipeline rather than the browser, it is what surfaces any editor/server
shaping divergence to the customer **before** material is consumed. Both jobs fail if the Arabic on
it is wrong, so every glyph here — the customer's text and the pipeline's own labels alike — is
shaped with harfbuzz and emitted as outlines (Rule 1). The proof is shaped by the same engine as the
print, so what the customer approves is what the press produces.

**Bilingual layout (Rule 5).** The page runs two mirrored columns: English left-aligned on the left
half, Arabic **end-anchored on the right half** against its exact harfbuzz advance. Each row's label
and value are placed as *separate runs* rather than one concatenated string, because a single
harfbuzz run is shaped in one direction — an Arabic label followed by a Latin order number would
come out reversed if they shared a run (T5's documented single-run limitation). Placing them
separately is what a bidi engine would do, and it keeps every run single-script.

The stole colour is shown as a **swatch** beside its name rather than as a hex string inside an
Arabic run, which keeps the mixed-direction problem off the page entirely and reads better besides.

**A class order's proof lists every graduate (phase-6 T8).** §6 names a "per-unit personalisation
list" among the proof's contents, and phase-6 Q15 makes the reason explicit: one approval gates all
sixty (§8), so the customer must be able to see all sixty names on the thing they approve. When
``units`` is supplied the list is one row per graduate, flowing onto continuation pages; the mockup
stays the **master** design, because that is what was drawn and the names are what varies. Without
``units`` the proof is exactly the one-page document it has been since Phase 4.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.services.render.document import (
    A4_HEIGHT_MM,
    A4_WIDTH_MM,
    COLUMNS,
    GAP_MM,
    INK,
    LABEL_SIZE_MM,
    MARGIN_MM,
    MUTED_INK,
    NOTE_SIZE_MM,
    PAPER,
    ROW_MM,
    SWATCH_MM,
    TITLE_SIZE_MM,
    OrderFacts,
    add,
    design_text_lines,
    hairline,
    metadata_row,
    mockup_paths,
    paginate,
    rect,
    render_pages,
    table_cell,
    text_path,
    title_row,
)
from app.services.render.fonts import ResolvedFont
from app.services.render.index_sheet import IndexUnit, folder_width
from app.services.render.labels import label
from app.services.render.scene import Scene, ScenePath

# The proof's mockup is the artwork the customer is approving, so it gets most of the page.
MOCKUP_TOP_MM = 36.0
MOCKUP_HEIGHT_MM = 118.0

# The page-1 baselines, hoisted out of `build_proof_scene` so the per-unit list can be split into
# pages before the first one is drawn.
_CAPTION_BASELINE_MM = MOCKUP_TOP_MM + MOCKUP_HEIGHT_MM + 6.0
_METADATA_TOP_MM = _CAPTION_BASELINE_MM + 14.0
# The §6 field list: order number, customer, stole, method, quantity.
_METADATA_ROWS = 5
_LIST_HEADING_MM = _METADATA_TOP_MM + _METADATA_ROWS * ROW_MM + 4.0

# The per-unit list (phase-6 T8). Page 1 shares its space with the mockup and the metadata block;
# a continuation page carries nothing but the heading and rows. The floor stops above the §5.5
# authority note, which stays on every page.
UNIT_ROW_MM = 6.0
UNIT_SIZE_MM = 3.6
UNIT_FLOOR_MM = 2.0
UNIT_NUMBER_COL_MM = 18.0
_UNITS_LATER_PAGE_TOP_MM = 34.0
_UNITS_BOTTOM_MM = A4_HEIGHT_MM - MARGIN_MM - 16.0


def _unit_capacity(top_mm: float) -> int:
    """How many graduate rows fit between a list heading and the authority note."""
    return max(1, int((_UNITS_BOTTOM_MM - top_mm) // UNIT_ROW_MM))


UNITS_FIRST_PAGE = _unit_capacity(_LIST_HEADING_MM)
UNITS_LATER_PAGE = _unit_capacity(_UNITS_LATER_PAGE_TOP_MM)


def _list_heading(font: ResolvedFont, *, baseline_mm: float) -> list[ScenePath]:
    """The bilingual "Printed text" heading, on page 1 and on every continuation page."""
    paths: list[ScenePath] = []
    for locale, x_mm, anchor in COLUMNS:
        add(
            paths,
            text_path(
                label("proof.personalisation", locale),
                font,
                x_mm=x_mm,
                baseline_mm=baseline_mm,
                size_mm=LABEL_SIZE_MM,
                fill=INK,
                anchor=anchor,
            ),
        )
    return paths


def _unit_rows(
    units: Sequence[IndexUnit],
    font: ResolvedFont,
    *,
    top_mm: float,
    width: int,
) -> list[ScenePath]:
    """One row per graduate: their number, then each field value as its own run.

    The number and the value are **separate runs**, never one string — the same single-script rule
    every bilingual line on these pages follows (`document.metadata_row`). The value is measured and
    shrunk to its column rather than truncated: this is the list the customer approves, so a name
    that is quietly cut short is a name approved wrong.
    """
    paths: list[ScenePath] = []
    keys: list[str] = []
    for unit in units:
        for key in unit.values:
            if key not in keys:
                keys.append(key)
    value_left = MARGIN_MM + UNIT_NUMBER_COL_MM
    value_total = A4_WIDTH_MM - MARGIN_MM - value_left
    value_width = value_total / max(len(keys), 1)

    for row, unit in enumerate(units, start=1):
        baseline = top_mm + row * UNIT_ROW_MM
        add(
            paths,
            text_path(
                f"{unit.unit_index:0{width}d}",
                font,
                x_mm=MARGIN_MM,
                baseline_mm=baseline,
                size_mm=UNIT_SIZE_MM,
                fill=MUTED_INK,
            ),
        )
        for column, key in enumerate(keys):
            add(
                paths,
                table_cell(
                    str(unit.values.get(key, "")),
                    font,
                    x_mm=value_left + column * value_width,
                    baseline_mm=baseline,
                    width_mm=value_width - GAP_MM,
                    size_mm=UNIT_SIZE_MM,
                    floor_mm=UNIT_FLOOR_MM,
                ),
            )
    return paths


def _continuation_page(
    units: Sequence[IndexUnit],
    *,
    label_font: ResolvedFont,
    width: int,
) -> Scene:
    """A page carrying nothing but more of the roster — heading, rows, and the authority note."""
    paths: list[ScenePath] = [rect(0.0, 0.0, A4_WIDTH_MM, A4_HEIGHT_MM, PAPER)]
    paths.extend(
        title_row(
            "proof.title", label_font, baseline_mm=MARGIN_MM + TITLE_SIZE_MM, size_mm=TITLE_SIZE_MM
        )
    )
    paths.append(hairline(MARGIN_MM + TITLE_SIZE_MM + 4.0))
    paths.extend(_list_heading(label_font, baseline_mm=_UNITS_LATER_PAGE_TOP_MM))
    paths.extend(_unit_rows(units, label_font, top_mm=_UNITS_LATER_PAGE_TOP_MM, width=width))
    paths.extend(_authority_note(label_font))
    return Scene(width_mm=A4_WIDTH_MM, height_mm=A4_HEIGHT_MM, paths=tuple(paths))


def _authority_note(font: ResolvedFont) -> list[ScenePath]:
    """The §5.5 note — why this document exists and what approving it means."""
    note_baseline = A4_HEIGHT_MM - MARGIN_MM
    paths: list[ScenePath] = [hairline(note_baseline - NOTE_SIZE_MM - 8.0)]
    for locale, x_mm, anchor in COLUMNS:
        add(
            paths,
            text_path(
                label("proof.authority_note", locale),
                font,
                x_mm=x_mm,
                baseline_mm=note_baseline - (0.0 if locale == "en" else NOTE_SIZE_MM + 2.0),
                size_mm=NOTE_SIZE_MM,
                fill=MUTED_INK,
                anchor=anchor,
            ),
        )
    return paths


def build_proof_scene(
    scene: Scene,
    *,
    facts: OrderFacts,
    label_font: ResolvedFont,
    units: Sequence[IndexUnit] | None = None,
    unit_width: int = 1,
) -> Scene:
    """Compose the A4 proof page (§6) — page 1 of the document.

    ``label_font`` must cover Arabic **and** Latin — the seeded Cairo/Amiri/Tajawal do; Roboto is
    Latin-only and would leave the Arabic column as missing glyphs.

    ``units``, when given, replaces the design's own text lines with §6's **per-unit personalisation
    list** — as many rows as fit here; :func:`build_proof_pages` carries the rest onto continuation
    pages. ``unit_width`` is the zero-padding width of the whole set, so a row's number reads the
    same on the proof as the folder it will print from does in the ZIP.
    """
    paths: list[ScenePath] = [rect(0.0, 0.0, A4_WIDTH_MM, A4_HEIGHT_MM, PAPER)]
    paths.extend(
        title_row(
            "proof.title", label_font, baseline_mm=MARGIN_MM + TITLE_SIZE_MM, size_mm=TITLE_SIZE_MM
        )
    )
    paths.append(hairline(MARGIN_MM + TITLE_SIZE_MM + 4.0))

    scale, mockup = mockup_paths(
        scene, facts.stole_hex, top_mm=MOCKUP_TOP_MM, height_mm=MOCKUP_HEIGHT_MM
    )
    paths.extend(mockup.paths)

    # A reduced mockup has to say so, and say what the real thing measures (§5.4).
    caption_baseline = _CAPTION_BASELINE_MM
    true_size = f"{scene.width_mm:g} × {scene.height_mm:g} mm"
    # Through `metadata_row`, so the Arabic label and the Latin measurement stay separate runs — a
    # single mixed run would be shaped as Latin and print the Arabic disconnected and reversed.
    paths.extend(
        metadata_row(
            "proof.true_size",
            true_size,
            true_size,
            baseline_mm=caption_baseline,
            font=label_font,
            size_mm=NOTE_SIZE_MM,
            fill=MUTED_INK,
        )
    )
    paths.extend(
        title_row(
            "proof.scaled_note",
            label_font,
            baseline_mm=caption_baseline + 5.0,
            size_mm=NOTE_SIZE_MM,
            fill=MUTED_INK,
        )
    )
    # The reduction factor is Latin, so it is its own centred run rather than appended to either.
    add(
        paths,
        text_path(
            f"{scale:.2f}×",
            label_font,
            x_mm=A4_WIDTH_MM / 2,
            baseline_mm=caption_baseline + 5.0,
            size_mm=NOTE_SIZE_MM,
            fill=MUTED_INK,
            anchor="middle",
        ),
    )

    # The §6 metadata block.
    top = _METADATA_TOP_MM
    paths.append(hairline(top - ROW_MM + 2.0))
    rows: tuple[tuple[str, str, str], ...] = (
        ("proof.order_number", facts.order_number, facts.order_number),
        ("proof.customer", facts.customer_name, facts.customer_name),
        ("proof.stole", facts.stole_name_ar, facts.stole_name_en),
        (
            "proof.method",
            label(f"method.{facts.method}", "ar"),
            label(f"method.{facts.method}", "en"),
        ),
        ("proof.quantity", str(facts.quantity), str(facts.quantity)),
    )
    for index, (key, value_ar, value_en) in enumerate(rows):
        baseline = top + index * ROW_MM
        paths.extend(metadata_row(key, value_ar, value_en, baseline_mm=baseline, font=label_font))
        if key == "proof.stole":
            # The colour itself, rather than a hex string trapped inside a bilingual line.
            paths.append(
                rect(
                    A4_WIDTH_MM / 2 - SWATCH_MM / 2,
                    baseline - SWATCH_MM,
                    SWATCH_MM,
                    SWATCH_MM,
                    facts.stole_hex,
                )
            )

    # The personalisation list. On an ordinary design that is the customer's own lines, printed
    # once, centred; on a class order it is one row per graduate (§6's "per-unit personalisation
    # list", phase-6 Q15), which is what the §8 approval actually covers.
    assert len(rows) == _METADATA_ROWS  # noqa: S101 — the hoisted baselines depend on this count
    heading_baseline = _LIST_HEADING_MM
    paths.extend(_list_heading(label_font, baseline_mm=heading_baseline))
    if units is None:
        for index, line in enumerate(design_text_lines(scene)):
            add(
                paths,
                text_path(
                    line,
                    label_font,
                    x_mm=A4_WIDTH_MM / 2,
                    baseline_mm=heading_baseline + (index + 1) * (ROW_MM - 1.0),
                    size_mm=LABEL_SIZE_MM,
                    fill=INK,
                    anchor="middle",
                ),
            )
    else:
        paths.extend(_unit_rows(units, label_font, top_mm=heading_baseline, width=unit_width))

    paths.extend(_authority_note(label_font))

    # The mockup's rasters ride along on the page: `_ordered_elements` puts each one back under
    # the design paths it belongs beneath, and the chrome keeps the order this function built it in.
    return Scene(
        width_mm=A4_WIDTH_MM,
        height_mm=A4_HEIGHT_MM,
        paths=tuple(paths),
        images=mockup.images,
    )


def build_proof_pages(
    scene: Scene,
    *,
    facts: OrderFacts,
    label_font: ResolvedFont,
    units: Sequence[IndexUnit] | None = None,
) -> list[Scene]:
    """The whole proof, one :class:`Scene` per page.

    An ordinary design is one page, exactly as it has been since Phase 4. A class order's roster
    overflows it, so the rows that do not fit under the mockup flow onto continuation pages — sixty
    graduates is what the customer is approving, and a proof that showed the first eight would be
    an approval of something narrower than the order (§8).
    """
    if units is None:
        return [build_proof_scene(scene, facts=facts, label_font=label_font)]

    width = folder_width(units)
    pages = paginate(units, first=UNITS_FIRST_PAGE, rest=UNITS_LATER_PAGE)
    scenes = [
        build_proof_scene(
            scene, facts=facts, label_font=label_font, units=pages[0], unit_width=width
        )
    ]
    scenes.extend(
        _continuation_page(page, label_font=label_font, width=width) for page in pages[1:]
    )
    return scenes


def render_proof_pdf(
    scene: Scene,
    *,
    facts: OrderFacts,
    label_font: ResolvedFont,
    units: Sequence[IndexUnit] | None = None,
) -> bytes:
    """Render the §6 customer proof as an A4 PDF — outlines only, no embedded font."""
    return render_pages(build_proof_pages(scene, facts=facts, label_font=label_font, units=units))
