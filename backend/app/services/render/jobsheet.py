"""The production job sheet — everything the press operator needs on one page (SPEC §6, Rule 5).

§6 asks for "a production job sheet with everything the press operator needs on one page". That is a
different reader from the proof: the operator is standing at the press with the cut files or the
transfer in hand, and needs the order it belongs to, how many, which method, which stole, and — for
vinyl — **which layer goes down first**. The layer order here is `Scene.colors()`, the same
first-seen stacking order T8 cuts the files in, so the sheet and the sheets agree by construction
rather than by coincidence.

Built exactly like the proof: one A4 page of glyph outlines (Rule 1) with the same two mirrored
bilingual columns (Rule 5), so a Libyan operator and a supplier can both read it.
"""

from __future__ import annotations

import cairosvg

from app.models.configurator import PrintMethod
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
    rect,
    text_path,
    title_row,
)
from app.services.render.fonts import ResolvedFont
from app.services.render.labels import label
from app.services.render.scene import Scene, ScenePath

# The mockup is a thumbnail here: the operator is checking identity, not approving artwork.
MOCKUP_TOP_MM = 34.0
MOCKUP_HEIGHT_MM = 86.0


def build_job_sheet_scene(
    scene: Scene,
    *,
    facts: OrderFacts,
    label_font: ResolvedFont,
) -> Scene:
    """Compose the one-page A4 job sheet (§6).

    ``label_font`` must cover Arabic **and** Latin (the seeded Cairo/Amiri/Tajawal do).
    """
    paths: list[ScenePath] = [rect(0.0, 0.0, A4_WIDTH_MM, A4_HEIGHT_MM, PAPER)]
    paths.extend(
        title_row(
            "jobsheet.title",
            label_font,
            baseline_mm=MARGIN_MM + TITLE_SIZE_MM,
            size_mm=TITLE_SIZE_MM,
        )
    )
    paths.append(hairline(MARGIN_MM + TITLE_SIZE_MM + 4.0))

    # A thumbnail of what is being pressed, over the stole colour, so the operator can match it.
    _, mockup = mockup_paths(
        scene, facts.stole_hex, top_mm=MOCKUP_TOP_MM, height_mm=MOCKUP_HEIGHT_MM
    )
    paths.extend(mockup.paths)

    top = MOCKUP_TOP_MM + MOCKUP_HEIGHT_MM + 14.0
    paths.append(hairline(top - ROW_MM + 2.0))
    rows: tuple[tuple[str, str, str], ...] = (
        ("jobsheet.order_number", facts.order_number, facts.order_number),
        ("jobsheet.customer", facts.customer_name, facts.customer_name),
        ("jobsheet.quantity", str(facts.quantity), str(facts.quantity)),
        (
            "jobsheet.method",
            label(f"method.{facts.method}", "ar"),
            label(f"method.{facts.method}", "en"),
        ),
        ("jobsheet.stole", facts.stole_name_ar, facts.stole_name_en),
        (
            "jobsheet.print_area",
            f"{scene.width_mm:g} × {scene.height_mm:g} mm",
            f"{scene.width_mm:g} × {scene.height_mm:g} mm",
        ),
    )
    for index, (key, value_ar, value_en) in enumerate(rows):
        baseline = top + index * ROW_MM
        paths.extend(metadata_row(key, value_ar, value_en, baseline_mm=baseline, font=label_font))
        if key == "jobsheet.stole":
            paths.append(
                rect(
                    A4_WIDTH_MM / 2 - SWATCH_MM / 2,
                    baseline - SWATCH_MM,
                    SWATCH_MM,
                    SWATCH_MM,
                    facts.stole_hex,
                )
            )

    # The press order. For vinyl this is the operating instruction: layer 1 goes down first, and it
    # is the same order T8 numbered the cut files in. A sublimation job is a single transfer sheet.
    layers_baseline = top + len(rows) * ROW_MM + 6.0
    paths.extend(
        title_row("jobsheet.layers", label_font, baseline_mm=layers_baseline, size_mm=LABEL_SIZE_MM)
    )

    colors = scene.colors()
    if facts.method == PrintMethod.vinyl.value and colors:
        for index, color in enumerate(colors):
            row_top = layers_baseline + 3.0 + index * ROW_MM
            paths.append(rect(MARGIN_MM, row_top, SWATCH_MM, SWATCH_MM, color))
            add(
                paths,
                text_path(
                    f"{index + 1}   {color}",
                    label_font,
                    x_mm=MARGIN_MM + SWATCH_MM + GAP_MM,
                    baseline_mm=row_top + SWATCH_MM,
                    size_mm=LABEL_SIZE_MM,
                    fill=INK,
                ),
            )
        last_baseline = layers_baseline + 3.0 + len(colors) * ROW_MM
    else:
        for locale, x_mm, anchor in COLUMNS:
            add(
                paths,
                text_path(
                    label("jobsheet.single_transfer", locale),
                    label_font,
                    x_mm=x_mm,
                    baseline_mm=layers_baseline + ROW_MM,
                    size_mm=LABEL_SIZE_MM,
                    fill=MUTED_INK,
                    anchor=anchor,
                ),
            )
        last_baseline = layers_baseline + ROW_MM

    # What the press is actually putting on the stole, so the operator can eyeball the result.
    text_baseline = last_baseline + 8.0
    paths.extend(
        title_row(
            "jobsheet.text_lines", label_font, baseline_mm=text_baseline, size_mm=LABEL_SIZE_MM
        )
    )
    for index, line in enumerate(design_text_lines(scene)):
        add(
            paths,
            text_path(
                line,
                label_font,
                x_mm=A4_WIDTH_MM / 2,
                baseline_mm=text_baseline + (index + 1) * (ROW_MM - 1.0),
                size_mm=NOTE_SIZE_MM,
                fill=INK,
                anchor="middle",
            ),
        )

    # The operator's thumbnail carries the customer's image too — matching what is being pressed is
    # the whole point of the mockup, and a missing photograph would make it match nothing.
    return Scene(
        width_mm=A4_WIDTH_MM,
        height_mm=A4_HEIGHT_MM,
        paths=tuple(paths),
        images=mockup.images,
    )


def render_job_sheet_pdf(
    scene: Scene,
    *,
    facts: OrderFacts,
    label_font: ResolvedFont,
) -> bytes:
    """Render the §6 job sheet as a **one-page** A4 PDF — outlines only, no embedded font."""
    svg = build_job_sheet_scene(scene, facts=facts, label_font=label_font).to_svg()
    return cairosvg.svg2pdf(bytestring=svg.encode("utf-8"))
