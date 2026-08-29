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
"""

from __future__ import annotations

import cairosvg

from app.services.render.document import (
    A4_HEIGHT_MM,
    A4_WIDTH_MM,
    COLUMNS,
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

# The proof's mockup is the artwork the customer is approving, so it gets most of the page.
MOCKUP_TOP_MM = 36.0
MOCKUP_HEIGHT_MM = 118.0


def build_proof_scene(
    scene: Scene,
    *,
    facts: OrderFacts,
    label_font: ResolvedFont,
) -> Scene:
    """Compose the A4 proof page (§6).

    ``label_font`` must cover Arabic **and** Latin — the seeded Cairo/Amiri/Tajawal do; Roboto is
    Latin-only and would leave the Arabic column as missing glyphs.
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
    caption_baseline = MOCKUP_TOP_MM + MOCKUP_HEIGHT_MM + 6.0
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
    top = caption_baseline + 14.0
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

    # The personalisation list: the customer's own lines, printed once, centred.
    heading_baseline = top + len(rows) * ROW_MM + 4.0
    for locale, x_mm, anchor in COLUMNS:
        add(
            paths,
            text_path(
                label("proof.personalisation", locale),
                label_font,
                x_mm=x_mm,
                baseline_mm=heading_baseline,
                size_mm=LABEL_SIZE_MM,
                fill=INK,
                anchor=anchor,
            ),
        )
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

    # The §5.5 authority note — why this document exists and what approving it means.
    note_baseline = A4_HEIGHT_MM - MARGIN_MM
    paths.append(hairline(note_baseline - NOTE_SIZE_MM - 8.0))
    for locale, x_mm, anchor in COLUMNS:
        add(
            paths,
            text_path(
                label("proof.authority_note", locale),
                label_font,
                x_mm=x_mm,
                baseline_mm=note_baseline - (0.0 if locale == "en" else NOTE_SIZE_MM + 2.0),
                size_mm=NOTE_SIZE_MM,
                fill=MUTED_INK,
                anchor=anchor,
            ),
        )

    # The mockup's rasters ride along on the page: `_ordered_elements` puts each one back under
    # the design paths it belongs beneath, and the chrome keeps the order this function built it in.
    return Scene(
        width_mm=A4_WIDTH_MM,
        height_mm=A4_HEIGHT_MM,
        paths=tuple(paths),
        images=mockup.images,
    )


def render_proof_pdf(
    scene: Scene,
    *,
    facts: OrderFacts,
    label_font: ResolvedFont,
) -> bytes:
    """Render the §6 customer proof as a one-page A4 PDF — outlines only, no embedded font."""
    svg = build_proof_scene(scene, facts=facts, label_font=label_font).to_svg()
    return cairosvg.svg2pdf(bytestring=svg.encode("utf-8"))
