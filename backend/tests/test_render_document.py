"""The shared page primitives behind the production documents (SPEC §6, Phase-6 T8).

``paginate``, ``fit_size_mm`` and ``render_pages`` are the three pieces the §7 master index and a
class order's proof were built on, and each is pure enough to pin down on its own. They are here
rather than in the two document suites because a defect in any of them shows up as a *wrong
document* in both — a roster missing its last page, an Arabic name overlapping the next column, or
a multi-page PDF that turns out to be one page.
"""

from __future__ import annotations

import io

import pytest
from app.services.render import fonts as render_fonts
from app.services.render.document import (
    A4_HEIGHT_MM,
    A4_WIDTH_MM,
    PAPER,
    fit_size_mm,
    paginate,
    rect,
    render_pages,
)
from app.services.render.scene import Scene
from app.services.render.shaping import shape_text
from pypdf import PdfReader

CAIRO_SHA = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"


@pytest.fixture(scope="module")
def font() -> render_fonts.ResolvedFont:
    return render_fonts.resolve_font("Cairo", CAIRO_SHA)


def _page() -> Scene:
    return Scene(
        width_mm=A4_WIDTH_MM,
        height_mm=A4_HEIGHT_MM,
        paths=(rect(0.0, 0.0, A4_WIDTH_MM, A4_HEIGHT_MM, PAPER),),
    )


# --- paginate -----------------------------------------------------------------------


def test_page_one_holds_less_than_the_pages_behind_it() -> None:
    """A first page carries a title and a facts block; the continuation pages carry only rows."""
    pages = paginate(list(range(20)), first=5, rest=8)
    assert [len(page) for page in pages] == [5, 8, 7]
    assert [row for page in pages for row in page] == list(range(20))


def test_a_roster_that_fits_stays_one_page() -> None:
    assert paginate([1, 2, 3], first=8, rest=8) == [[1, 2, 3]]


def test_an_exact_fit_does_not_add_an_empty_page() -> None:
    """The off-by-one that would print a blank continuation sheet for every 5-row order."""
    assert paginate(list(range(5)), first=5, rest=8) == [[0, 1, 2, 3, 4]]


def test_an_empty_roster_is_still_one_page() -> None:
    """A document with no rows is a document; returning no pages would be a zero-page PDF."""
    assert paginate([], first=5, rest=8) == [[]]


def test_a_page_that_holds_nothing_is_refused() -> None:
    with pytest.raises(ValueError):
        paginate([1], first=0, rest=8)


# --- fit_size_mm --------------------------------------------------------------------


def test_a_value_that_fits_is_left_at_its_size(font: render_fonts.ResolvedFont) -> None:
    """Shrink-only, never grow (phase-6 Q10's rule, applied to a column)."""
    assert fit_size_mm("سارة", font, width_mm=200.0, size_mm=3.6, floor_mm=2.0) == 3.6


def test_a_value_too_wide_is_shrunk_until_it_fits(font: render_fonts.ResolvedFont) -> None:
    """Measured with harfbuzz, so a lam-alef ligature is not counted as two glyphs (§5.8-5)."""
    long_name = "محمد" * 30
    width_mm = 40.0
    size_mm = fit_size_mm(long_name, font, width_mm=width_mm, size_mm=3.6, floor_mm=0.1)

    assert size_mm < 3.6
    fitted = shape_text(long_name, font, font_size_mm=size_mm).extent.advance_mm
    assert fitted <= width_mm + 1e-6


def test_the_shrink_stops_at_the_floor(font: render_fonts.ResolvedFont) -> None:
    """A value too small to read is not a rendering; the floor is what keeps the table legible."""
    assert fit_size_mm("محمد" * 200, font, width_mm=5.0, size_mm=3.6, floor_mm=2.0) == 2.0


def test_a_blank_value_does_not_divide_by_its_own_advance(font: render_fonts.ResolvedFont) -> None:
    assert fit_size_mm("   ", font, width_mm=40.0, size_mm=3.6, floor_mm=2.0) == 3.6


# --- render_pages -------------------------------------------------------------------


def test_one_scene_renders_one_page() -> None:
    """A single-page document must not pick up merge machinery it does not need."""
    pdf = render_pages([_page()])
    assert pdf.startswith(b"%PDF")
    assert len(PdfReader(io.BytesIO(pdf)).pages) == 1


def test_many_scenes_render_one_pdf_of_many_pages() -> None:
    """`cairosvg.svg2pdf` emits one page per SVG; this is where a roster becomes one document."""
    reader = PdfReader(io.BytesIO(render_pages([_page() for _ in range(7)])))
    assert len(reader.pages) == 7
    for page in reader.pages:
        assert "/Font" not in str(page.get("/Resources"))


def test_a_document_with_no_pages_is_refused() -> None:
    with pytest.raises(ValueError):
        render_pages([])
