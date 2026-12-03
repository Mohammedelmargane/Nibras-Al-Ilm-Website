"""The production job sheet (SPEC §6, Phase-4 T9).

§6 wants "everything the press operator needs on one page". These tests hold that literally: one A4
page, the operator's fields on it, the vinyl layer order matching the order T8 cut the files in, and
— as everywhere in this pipeline — not a single live glyph (Rule 1).
"""

from __future__ import annotations

import io
import re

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
from app.services.render.jobsheet import build_job_sheet_scene, render_job_sheet_pdf
from app.services.render.labels import label
from app.services.render.scene import Scene, ScenePath
from app.services.render.vinyl import VinylProfile, render_vinyl_cut_files
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path
from pypdf import PdfReader

PT_PER_MM = 72.0 / 25.4
STOLE_WIDTH_MM = 250.0
STOLE_HEIGHT_MM = 1600.0
GOLD = "#c9a227"
WHITE = "#ffffff"

CAIRO_SHA = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"

FACTS = OrderFacts(
    order_number="NB-2026-0007",
    customer_name="Fatima",
    stole_name_ar="كحلي",
    stole_name_en="Navy",
    stole_hex="#1b2a4a",
    method="vinyl",
    quantity=12,
)


@pytest.fixture(scope="module")
def label_font() -> render_fonts.ResolvedFont:
    return render_fonts.resolve_font("Cairo", CAIRO_SHA)


def _rect_path(left: float, top: float, width: float, height: float, fill: str) -> ScenePath:
    right, bottom = left + width, top + height
    return ScenePath(
        path_d=f"M{left} {top} L{right} {top} L{right} {bottom} L{left} {bottom} Z",
        fill=fill,
        object_index=0,
        text="",
        area_mm2=width * height,
    )


def _design() -> Scene:
    return Scene(
        width_mm=STOLE_WIDTH_MM,
        height_mm=STOLE_HEIGHT_MM,
        paths=(
            _rect_path(10, 20, 30, 40, GOLD),
            _rect_path(60, 200, 20, 20, WHITE),
        ),
    )


def _bbox(path_d: str) -> tuple[float, float, float, float]:
    pen = BoundsPen(None)
    parse_path(path_d, pen)
    assert pen.bounds is not None
    return pen.bounds


def test_the_job_sheet_is_exactly_one_a4_page(label_font: render_fonts.ResolvedFont) -> None:
    """§6: 'everything the press operator needs on **one page**'."""
    pdf = render_job_sheet_pdf(_design(), facts=FACTS, label_font=label_font)
    reader = PdfReader(io.BytesIO(pdf))

    assert len(reader.pages) == 1
    page = reader.pages[0]
    assert float(page.mediabox.width) / PT_PER_MM == pytest.approx(A4_WIDTH_MM, abs=1e-3)
    assert float(page.mediabox.height) / PT_PER_MM == pytest.approx(A4_HEIGHT_MM, abs=1e-3)

    # Nothing runs off the sheet: every placed run stays inside the margins.
    scene = build_job_sheet_scene(_design(), facts=FACTS, label_font=label_font)
    for path in scene.paths:
        if not path.text:
            continue
        min_x, min_y, max_x, max_y = _bbox(path.path_d)
        assert min_x >= MARGIN_MM - 1.0 and max_x <= A4_WIDTH_MM - MARGIN_MM + 1.0
        assert min_y >= 0.0 and max_y <= A4_HEIGHT_MM


def test_the_operator_fields_are_all_present(label_font: render_fonts.ResolvedFont) -> None:
    scene = build_job_sheet_scene(_design(), facts=FACTS, label_font=label_font)
    texts = {path.text for path in scene.paths}

    assert FACTS.order_number in texts
    assert any(FACTS.customer_name in text for text in texts)
    assert any(str(FACTS.quantity) in text for text in texts)
    assert any(label("method.vinyl", "en") in text for text in texts)
    assert any(FACTS.stole_name_en in text for text in texts)
    assert FACTS.stole_name_ar in texts
    assert any("250 × 1600 mm" in text for text in texts)  # the print area, at true size
    assert label("jobsheet.title", "ar") in texts and label("jobsheet.title", "en") in texts


def test_the_layer_order_matches_the_order_the_cut_files_were_numbered_in(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """The sheet and the sheets must agree: both come from `Scene.colors()`, by construction."""
    design = _design()
    scene = build_job_sheet_scene(design, facts=FACTS, label_font=label_font)
    cut_files = render_vinyl_cut_files(design, profile=VinylProfile())

    listed = [path.text for path in scene.paths if path.text.startswith(("1 ", "2 "))]
    assert listed == [f"{cut.layer_index}   {cut.color}" for cut in cut_files]
    # Each layer also gets its colour as a swatch the operator can match against the vinyl.
    swatches = [path.fill for path in scene.paths if path.area_mm2 == 16.0 and not path.text]
    assert GOLD in swatches and WHITE in swatches


def test_a_sublimation_job_shows_a_single_transfer_instead_of_layers(
    label_font: render_fonts.ResolvedFont,
) -> None:
    facts = OrderFacts(
        order_number=FACTS.order_number,
        customer_name=FACTS.customer_name,
        stole_name_ar=FACTS.stole_name_ar,
        stole_name_en=FACTS.stole_name_en,
        stole_hex=FACTS.stole_hex,
        method="sublimation",
        quantity=1,
    )
    scene = build_job_sheet_scene(_design(), facts=facts, label_font=label_font)
    texts = {path.text for path in scene.paths}

    assert label("jobsheet.single_transfer", "ar") in texts
    assert label("jobsheet.single_transfer", "en") in texts
    assert not [text for text in texts if text.startswith(("1 ", "2 "))]  # no layer list
    assert any(label("method.sublimation", "ar") == text for text in texts)


def test_the_job_sheet_carries_no_live_text(label_font: render_fonts.ResolvedFont) -> None:
    """Rule 1 reaches the shop floor too: the operator's page is outlines, not a font."""
    pdf = render_job_sheet_pdf(_design(), facts=FACTS, label_font=label_font)
    page = PdfReader(io.BytesIO(pdf)).pages[0]
    content = page.get_contents().get_data().decode("latin-1")

    assert "/Font" not in str(page.get("/Resources"))
    assert "Tj" not in content and "TJ" not in content
    assert (
        "<text" not in build_job_sheet_scene(_design(), facts=FACTS, label_font=label_font).to_svg()
    )


def test_no_job_sheet_run_mixes_arabic_with_latin(label_font: render_fonts.ResolvedFont) -> None:
    """The same invariant as the proof: one harfbuzz run, one script (see test_proof.py)."""
    scene = build_job_sheet_scene(_design(), facts=FACTS, label_font=label_font)
    mixed = [
        path.text
        for path in scene.paths
        if path.object_index == PRODUCTION_CHROME
        and contains_arabic(path.text)
        and re.search(r"[A-Za-z]", path.text)
    ]
    assert mixed == []
