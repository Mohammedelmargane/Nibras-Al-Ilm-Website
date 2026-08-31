"""The customer proof PDF (SPEC §6, §5.5, Phase-4 T9).

The proof is the artefact the §8 gate turns on, so its Arabic has to be *right*, not merely present.
These tests assert that by re-parsing the emitted document: the Arabic label outlines are compared
against independently harfbuzz-shaped outlines, and against the isolated-letterform rendering a
non-shaping PDF text layer would have produced — the exact failure ADR-001 exists to prevent.
"""

from __future__ import annotations

import io
import re
from xml.etree import ElementTree

import pytest
from app.core.arabic import contains_arabic
from app.services.render import fonts as render_fonts
from app.services.render.document import (
    A4_HEIGHT_MM,
    A4_WIDTH_MM,
    MARGIN_MM,
    PRODUCTION_CHROME,
    OrderFacts,
)
from app.services.render.index_sheet import IndexUnit
from app.services.render.labels import label
from app.services.render.proof import (
    MOCKUP_HEIGHT_MM,
    MOCKUP_TOP_MM,
    NOTE_SIZE_MM,
    build_proof_pages,
    build_proof_scene,
    render_proof_pdf,
)
from app.services.render.scene import Scene, ScenePath, build_scene
from app.services.render.shaping import shape_text
from app.services.render.vinyl import VinylProfile, vinyl_cut_scene
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path
from pypdf import PdfReader

SVG_NS = "{http://www.w3.org/2000/svg}"
PT_PER_MM = 72.0 / 25.4

STOLE_WIDTH_MM = 250.0
STOLE_HEIGHT_MM = 1600.0
GOLD = "#c9a227"

CAIRO_SHA = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"
AMIRI_SHA = "8f4a9e621ca328439dfe83e25ac9016f7e5b56a497512fd83da14b82f5401747"
ROBOTO_SHA = "e899ddffc224cb5db4f6c31eb9e3f08adf691a02c0284d2ccad853cce619d138"

FACTS = OrderFacts(
    order_number="NB-2026-0001",
    customer_name="Ahmed Salem",
    stole_name_ar="كحلي",
    stole_name_en="Navy",
    stole_hex="#1b2a4a",
    method="vinyl",
    quantity=3,
)


@pytest.fixture(scope="module")
def label_font() -> render_fonts.ResolvedFont:
    # Cairo covers Arabic *and* Latin — a bilingual document needs both scripts from one face.
    return render_fonts.resolve_font("Cairo", CAIRO_SHA)


@pytest.fixture(scope="module")
def design() -> Scene:
    font = render_fonts.resolve_font("Amiri", AMIRI_SHA)
    return build_scene(
        {
            "objects": [
                {
                    "type": "Textbox",
                    "text": "مبروك",
                    "fontFamily": "Amiri",
                    "fontSize": 30,
                    "fill": GOLD,
                    "left": 20,
                    "top": 100,
                    "width": 150,
                    "direction": "rtl",
                    "textAlign": "right",
                },
                {
                    "type": "Textbox",
                    "text": "Class of 2026",
                    "fontFamily": "Amiri",
                    "fontSize": 20,
                    "fill": "#ffffff",
                    "left": 20,
                    "top": 300,
                    "width": 200,
                    "direction": "ltr",
                },
            ]
        },
        width_mm=STOLE_WIDTH_MM,
        height_mm=STOLE_HEIGHT_MM,
        fonts={"Amiri": font},
    )


def _bbox(path_d: str) -> tuple[float, float, float, float]:
    pen = BoundsPen(None)
    parse_path(path_d, pen)
    assert pen.bounds is not None
    return pen.bounds


def _by_text(scene: Scene, text: str) -> ScenePath:
    matches = [path for path in scene.paths if path.text == text]
    assert matches, f"no placed run carries {text!r}"
    return matches[0]


def test_arabic_labels_are_shaped_and_joined_not_isolated_letterforms(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """Rule 5 / §5.5: the proof's Arabic is harfbuzz-shaped, so it joins — the whole point."""
    page = build_proof_scene(design, facts=FACTS, label_font=label_font)
    arabic_title = label("proof.title", "ar")
    placed = _by_text(page, arabic_title)

    # It is exactly what shaping the same string produces (same outlines, merely translated).
    shaped = shape_text(arabic_title, label_font, font_size_mm=7.0)
    assert _bbox(placed.path_d)[2] - _bbox(placed.path_d)[0] == pytest.approx(
        _bbox(shaped.path_d)[2] - _bbox(shaped.path_d)[0], abs=1e-6
    )

    # And it is NOT the isolated-letterform rendering a non-shaping PDF text layer would emit:
    # joining/ligatures make the shaped run materially narrower than per-character shaping.
    isolated = sum(
        shape_text(char, label_font, font_size_mm=7.0).extent.advance_mm for char in arabic_title
    )
    assert shaped.extent.advance_mm < isolated


def test_the_two_language_columns_read_outward_from_their_own_margins(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """Rule 5: Arabic is end-anchored on the right, English start-anchored on the left."""
    page = build_proof_scene(design, facts=FACTS, label_font=label_font)

    arabic = _bbox(_by_text(page, label("proof.title", "ar")).path_d)
    english = _bbox(_by_text(page, label("proof.title", "en")).path_d)

    assert english[0] == pytest.approx(MARGIN_MM, abs=1.0)  # flush to the left margin
    assert arabic[2] == pytest.approx(A4_WIDTH_MM - MARGIN_MM, abs=1.0)  # flush to the right
    assert arabic[0] > A4_WIDTH_MM / 2  # the Arabic column stays in the right half
    assert english[2] < A4_WIDTH_MM / 2


def test_an_arabic_row_keeps_its_latin_value_in_its_own_run(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """A Latin order number inside an Arabic run would be reversed; it gets its own run instead."""
    page = build_proof_scene(design, facts=FACTS, label_font=label_font)

    arabic_label = _bbox(_by_text(page, f"{label('proof.order_number', 'ar')}:").path_d)

    # The Arabic column places the value as its own run; the English column may safely concatenate
    # (label and value are both Latin there, so a single LTR run is correct).
    bare_value_runs = [path for path in page.paths if path.text == FACTS.order_number]
    assert len(bare_value_runs) == 1
    arabic_value = _bbox(bare_value_runs[0].path_d)
    assert arabic_value[0] > A4_WIDTH_MM / 2  # it lives in the Arabic column
    assert arabic_value[2] < arabic_label[0]  # and sits to the *left* of its Arabic label
    assert any(
        path.text == f"{label('proof.order_number', 'en')}: {FACTS.order_number}"
        for path in page.paths
    )


def test_every_section_6_proof_field_is_on_the_page(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    page = build_proof_scene(design, facts=FACTS, label_font=label_font)
    texts = {path.text for path in page.paths}

    assert FACTS.order_number in texts
    assert any(FACTS.customer_name in text for text in texts)
    assert any(FACTS.stole_name_en in text for text in texts)  # stole, named per column
    assert FACTS.stole_name_ar in texts
    assert any(label("method.vinyl", "en") in text for text in texts)  # method
    assert any(str(FACTS.quantity) == text or text.endswith(str(FACTS.quantity)) for text in texts)
    # The per-unit personalisation list: the design's own lines.
    assert "مبروك" in texts and "Class of 2026" in texts
    # The stole colour is a swatch, not a hex string trapped in a bilingual line.
    assert any(path.fill == FACTS.stole_hex for path in page.paths)


def test_the_mockup_is_reduced_into_its_box_and_says_so(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """A 1600 mm stole cannot print at 1:1, so the page states the true size and the reduction."""
    page = build_proof_scene(design, facts=FACTS, label_font=label_font)

    backdrop = next(path for path in page.paths if path.fill == FACTS.stole_hex)
    min_x, min_y, max_x, max_y = _bbox(backdrop.path_d)
    assert min_x >= MARGIN_MM - 0.01 and max_x <= A4_WIDTH_MM - MARGIN_MM + 0.01
    assert min_y >= MOCKUP_TOP_MM - 0.01 and max_y <= MOCKUP_TOP_MM + MOCKUP_HEIGHT_MM + 0.01

    # Aspect preserved: the stole is 6.4× taller than wide, and so is its mockup.
    assert (max_y - min_y) / (max_x - min_x) == pytest.approx(
        STOLE_HEIGHT_MM / STOLE_WIDTH_MM, rel=1e-6
    )
    assert any("250 × 1600 mm" in path.text for path in page.paths)
    assert any(label("proof.scaled_note", "en") in path.text for path in page.paths)


def test_the_proof_carries_the_section_5_5_authority_note(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    page = build_proof_scene(design, facts=FACTS, label_font=label_font)
    texts = {path.text for path in page.paths}

    assert label("proof.authority_note", "ar") in texts
    assert label("proof.authority_note", "en") in texts


def test_the_proof_pdf_is_one_a4_page_of_outlines(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """Rule 1 / §6: no live text object, no embedded font — the labels are outlines too."""
    pdf = render_proof_pdf(design, facts=FACTS, label_font=label_font)
    reader = PdfReader(io.BytesIO(pdf))

    assert len(reader.pages) == 1
    page = reader.pages[0]
    assert float(page.mediabox.width) / PT_PER_MM == pytest.approx(A4_WIDTH_MM, abs=1e-3)
    assert float(page.mediabox.height) / PT_PER_MM == pytest.approx(A4_HEIGHT_MM, abs=1e-3)

    content = page.get_contents().get_data().decode("latin-1")
    assert "/Font" not in str(page.get("/Resources"))
    assert "Tj" not in content and "TJ" not in content

    svg = build_proof_scene(design, facts=FACTS, label_font=label_font).to_svg()
    root = ElementTree.fromstring(svg)
    assert root.findall(f".//{SVG_NS}text") == []


def test_a_design_with_no_text_still_renders(label_font: render_fonts.ResolvedFont) -> None:
    empty = Scene(width_mm=STOLE_WIDTH_MM, height_mm=STOLE_HEIGHT_MM, paths=())
    pdf = render_proof_pdf(empty, facts=FACTS, label_font=label_font)

    assert pdf.startswith(b"%PDF")
    page = build_proof_scene(empty, facts=FACTS, label_font=label_font)
    assert label("proof.order_number", "ar") + ":" in {path.text for path in page.paths}


def test_labels_are_data_with_a_graceful_locale_fallback() -> None:
    """§12/Rule 4: user-facing copy lives in the label files, and a gap falls back, never blanks."""
    from app.services.render import labels as label_module

    assert label("proof.title", "ar") != label("proof.title", "en")
    assert label("method.sublimation", "ar") and label("method.sublimation", "en")

    # Arabic-primary with a graceful fallback to the default locale (§12), exactly as the
    # notification templates resolve: a key missing from `en` still prints, in Arabic.
    label_module._LABELS["ar"]["proof.__probe__"] = "مجس"
    try:
        assert label_module.label("proof.__probe__", "en") == "مجس"
    finally:
        del label_module._LABELS["ar"]["proof.__probe__"]

    with pytest.raises(label_module.UnknownLabel):
        label("proof.__missing__", "en")


def test_a_latin_only_label_font_is_the_callers_responsibility() -> None:
    """Documented contract: Cairo/Amiri/Tajawal cover both scripts, Roboto does not."""
    roboto = render_fonts.resolve_font("Roboto", ROBOTO_SHA)
    arabic = shape_text(label("proof.title", "ar"), roboto, font_size_mm=7.0)
    cairo = render_fonts.resolve_font("Cairo", CAIRO_SHA)
    shaped = shape_text(label("proof.title", "ar"), cairo, font_size_mm=7.0)

    # Roboto has no Arabic coverage, so it cannot produce the same outlines Cairo does.
    assert arabic.path_d != shaped.path_d


def _mixed_script_runs(scene: Scene) -> list[str]:
    """Pipeline-placed runs that mix Arabic with Latin letters — always a rendering bug.

    A harfbuzz run is shaped in one script and one direction. A label that concatenates Arabic with
    a Latin value gets shaped as whichever script wins, so the other half comes out unjoined and in
    logical order — the disconnected, reversed Arabic ADR-001 forbids. Every bilingual line must
    therefore be built from separate single-script runs.

    Only the pipeline's own chrome is held to this: the *customer's* design lines may legitimately
    mix scripts, and splitting those needs full bidi itemisation (T5's standing deferral).
    """
    return [
        path.text
        for path in scene.paths
        if path.object_index == PRODUCTION_CHROME
        and contains_arabic(path.text)
        and re.search(r"[A-Za-z]", path.text)
    ]


def test_no_document_run_mixes_arabic_with_latin(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """The regression guard for the true-size caption, which shipped as one mixed run."""
    page = build_proof_scene(design, facts=FACTS, label_font=label_font)
    assert _mixed_script_runs(page) == []


def test_the_true_size_caption_is_split_into_single_script_runs(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """The Arabic caption label and the Latin measurement are separate runs, correctly ordered."""
    page = build_proof_scene(design, facts=FACTS, label_font=label_font)

    arabic_label = _by_text(page, f"{label('proof.true_size', 'ar')}:")
    assert not re.search(r"[A-Za-z]", arabic_label.text)  # pure Arabic, so it shapes as Arabic

    # Its outlines are exactly what shaping the Arabic alone produces...
    shaped = shape_text(arabic_label.text, label_font, font_size_mm=NOTE_SIZE_MM)
    label_box = _bbox(arabic_label.path_d)
    assert label_box[2] - label_box[0] == pytest.approx(
        _bbox(shaped.path_d)[2] - _bbox(shaped.path_d)[0], abs=1e-6
    )
    # ...and joined, not the isolated letterforms a mixed run would have produced.
    isolated = sum(
        shape_text(char, label_font, font_size_mm=NOTE_SIZE_MM).extent.advance_mm
        for char in arabic_label.text
    )
    assert shaped.extent.advance_mm < isolated

    # The measurement is its own run, sitting to the left of the Arabic label.
    measurement = [
        path
        for path in page.paths
        if path.text == "250 × 1600 mm" and _bbox(path.path_d)[0] > A4_WIDTH_MM / 2
    ]
    assert len(measurement) == 1
    assert _bbox(measurement[0].path_d)[2] < label_box[0]


def test_the_reduction_note_appears_in_both_languages(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """Rule 5: an English-only line on a bilingual document is a gap, not a shortcut."""
    page = build_proof_scene(design, facts=FACTS, label_font=label_font)
    texts = {path.text for path in page.paths}

    assert label("proof.scaled_note", "ar") in texts
    assert label("proof.scaled_note", "en") in texts
    assert any(text.endswith("×") and text[0].isdigit() for text in texts)  # the factor, alone


# --- The curve on the two artefacts a person acts on (SPEC §5.7, §6, Phase-5 T8) ---------------


def test_a_curved_design_agrees_between_the_proof_and_the_cut_file(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """The customer approves the arc the operator cuts — one scene, two artefacts (§6, §8).

    The proof is what the §8 gate turns on, so an arc that reached the cut file at a different shape
    from the one on the proof would be approved sight-unseen and pressed wrong. Both artefacts are
    built from the *same* `Scene`, and this asserts that end of it by re-parsing both: the proof's
    mockup is the design reduced uniformly, the cut file is the design mirrored, and neither
    transformation may change the arc's proportions.
    """
    font = render_fonts.resolve_font("Roboto", ROBOTO_SHA)

    def stole(**extra: object) -> Scene:
        obj = {
            "type": "Textbox",
            "text": "Class of 2026",
            "fontFamily": "Roboto",
            "fontSize": 24,
            "fill": GOLD,
            "left": 20,
            "top": 100,
            "width": 200,
            "direction": "ltr",
            "textAlign": "center",
        }
        obj.update(extra)
        return build_scene(
            {"objects": [obj]},
            width_mm=STOLE_WIDTH_MM,
            height_mm=STOLE_HEIGHT_MM,
            fonts={"Roboto": font},
        )

    curved = stole(curvature=65)
    proof = build_proof_scene(curved, facts=FACTS, label_font=label_font)
    cut = vinyl_cut_scene(curved, GOLD, profile=VinylProfile())

    def design_box(scene: Scene) -> tuple[float, float, float, float]:
        """The customer's own artwork, with the page/sheet chrome filtered out."""
        artwork = [path for path in scene.paths if path.object_index != PRODUCTION_CHROME]
        assert artwork, "the design is missing from the artefact"
        boxes = [_bbox(path.path_d) for path in artwork]
        return (
            min(box[0] for box in boxes),
            min(box[1] for box in boxes),
            max(box[2] for box in boxes),
            max(box[3] for box in boxes),
        )

    def aspect(box: tuple[float, float, float, float]) -> float:
        return (box[2] - box[0]) / (box[3] - box[1])

    proof_box, cut_box = design_box(proof), design_box(cut)
    # The proof reduces uniformly and the cut file mirrors on x — neither changes the ratio the arc
    # inscribes, so the shape the customer approves is the shape the cutter is handed.
    assert aspect(proof_box) == pytest.approx(aspect(cut_box), rel=1e-3)
    # The cut file is at true size; the proof says so and shows it reduced.
    assert (cut_box[2] - cut_box[0]) > (proof_box[2] - proof_box[0])

    # And both carry the *curve*, not a flat line that happens to share a bounding box: the same
    # string laid straight is a fraction of the height on either artefact.
    flat = stole()
    assert (
        aspect(design_box(build_proof_scene(flat, facts=FACTS, label_font=label_font)))
        > aspect(proof_box) * 2
    )
    assert (
        aspect(design_box(vinyl_cut_scene(flat, GOLD, profile=VinylProfile())))
        > aspect(cut_box) * 2
    )


# --- The per-unit personalisation list (§6, Phase-6 T8) ------------------------------


def _roster(count: int) -> list[IndexUnit]:
    """A class roster as the frozen order holds it — distinct Arabic names, 1-based."""
    given = ["سارة", "أحمد", "فاطمة", "محمد", "عائشة", "مريم", "يوسف", "خديجة", "إبراهيم", "زينب"]
    family = ["الطرابلسي", "المصراتي", "البنغازي", "الزنتاني", "السبهاوي", "الدرناوي", "الأجدابي"]
    units = []
    for index in range(1, count + 1):
        first = given[(index - 1) % len(given)]
        last = family[((index - 1) // len(given)) % len(family)]
        name = f"{first} {last}"
        units.append(
            IndexUnit(unit_index=index, label=name.replace(" ", "_"), values={"name": name})
        )
    return units


def test_a_class_orders_proof_lists_every_graduate(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """§6's "per-unit personalisation list": one approval gates all sixty (§8, phase-6 Q15)."""
    units = _roster(60)
    pages = build_proof_pages(design, facts=FACTS, label_font=label_font, units=units)

    printed = [path.text for page in pages for path in page.paths if path.text]
    for unit in units:
        assert printed.count(unit.values["name"]) == 1, unit.unit_index


def test_a_class_orders_proof_flows_onto_continuation_pages(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """Sixty names do not fit under the mockup; a proof showing eight approves the wrong thing."""
    pdf = render_proof_pdf(design, facts=FACTS, label_font=label_font, units=_roster(60))
    reader = PdfReader(io.BytesIO(pdf))

    assert len(reader.pages) > 1
    for page in reader.pages:
        assert float(page.mediabox.width) / PT_PER_MM == pytest.approx(A4_WIDTH_MM, abs=1e-3)
        assert float(page.mediabox.height) / PT_PER_MM == pytest.approx(A4_HEIGHT_MM, abs=1e-3)
        assert "/Font" not in str(page.get("/Resources"))
        content = page.get_contents().get_data().decode("latin-1")
        assert "Tj" not in content and "TJ" not in content


def test_an_ordinary_design_still_produces_exactly_one_page(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """Nothing about the Phase-4 proof moves when no roster is supplied."""
    assert len(build_proof_pages(design, facts=FACTS, label_font=label_font)) == 1
    assert (
        len(
            PdfReader(
                io.BytesIO(render_proof_pdf(design, facts=FACTS, label_font=label_font))
            ).pages
        )
        == 1
    )


def test_every_proof_page_carries_the_authority_note(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """§5.5: a continuation sheet read on its own must still say what approving it means."""
    pages = build_proof_pages(design, facts=FACTS, label_font=label_font, units=_roster(60))
    note = label("proof.authority_note", "ar")
    for page in pages:
        assert note in {path.text for path in page.paths}


def test_a_graduates_number_and_name_are_separate_runs(
    design: Scene, label_font: render_fonts.ResolvedFont
) -> None:
    """The single-script rule (`document.metadata_row`): a mixed run reverses the Arabic."""
    pages = build_proof_pages(design, facts=FACTS, label_font=label_font, units=_roster(12))
    printed = [path.text for page in pages for path in page.paths if path.text]

    assert "01" in printed
    assert not any(
        any(char.isdigit() and char.isascii() for char in text)
        and any("؀" <= char <= "ۿ" for char in text)
        for text in printed
    )
