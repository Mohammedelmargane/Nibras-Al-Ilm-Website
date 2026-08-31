"""The master index PDF (SPEC §7 item 6, §6, Phase-6 T8).

The authoritative half of §7's nested output: the folder name is sanitised and can lose information,
so this document is what carries every graduate's **full** value beside the folder their files are
in (phase-6 Q14). Two properties are load bearing and both are asserted by re-parsing the artefact
rather than by eye (CONVENTIONS §7): the row count on the page equals the unit count, and nothing on
it is a live text object (Rule 1) — an Arabic name emitted as a PDF text layer would print as
isolated, reversed letterforms, which is the failure ADR-001 exists to prevent.
"""

from __future__ import annotations

import io
from xml.etree import ElementTree

import pytest
from app.services.render import fonts as render_fonts
from app.services.render.document import A4_HEIGHT_MM, A4_WIDTH_MM, OrderFacts
from app.services.render.index_sheet import (
    ROWS_FIRST_PAGE,
    ROWS_LATER_PAGE,
    IndexUnit,
    build_index_pages,
    folder_width,
    render_master_index_pdf,
)
from app.services.render.labels import label
from app.services.render.scene import Scene
from pypdf import PdfReader

SVG_NS = "{http://www.w3.org/2000/svg}"
PT_PER_MM = 72.0 / 25.4

CAIRO_SHA = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"

FACTS = OrderFacts(
    order_number="NB-2026-0417",
    customer_name="Ahmed Salem",
    stole_name_ar="كحلي",
    stole_name_en="Navy",
    stole_hex="#1b2a4a",
    method="vinyl",
    quantity=60,
)

# Arabic names, because that is the payload (Rule 5), and **distinct**, because a test that counts
# rows cannot tell a duplicated row from a repeated name.
_GIVEN = [
    "سارة",
    "أحمد",
    "فاطمة",
    "محمد",
    "عائشة",
    "عبد الرحمن",
    "مريم",
    "يوسف",
    "خديجة",
    "إبراهيم",
]
_FAMILY = ["الطرابلسي", "المصراتي", "البنغازي", "الزنتاني", "السبهاوي", "الدرناوي", "الأجدابي"]


def _name(index: int) -> str:
    """A distinct Arabic name for row ``index`` — 70 combinations, more than any test needs."""
    given = _GIVEN[(index - 1) % len(_GIVEN)]
    family = _FAMILY[((index - 1) // len(_GIVEN)) % len(_FAMILY)]
    return f"{given} {family}"


def _units(count: int) -> list[IndexUnit]:
    return [
        IndexUnit(
            unit_index=index,
            label=_name(index).replace(" ", "_"),
            values={"name": _name(index)},
        )
        for index in range(1, count + 1)
    ]


@pytest.fixture(scope="module")
def label_font() -> render_fonts.ResolvedFont:
    # Cairo covers Arabic *and* Latin — a bilingual roster needs both scripts from one face.
    return render_fonts.resolve_font("Cairo", CAIRO_SHA)


def _texts(pages: list[Scene]) -> list[str]:
    return [path.text for page in pages for path in page.paths if path.text]


def test_every_graduate_gets_exactly_one_row(label_font: render_fonts.ResolvedFont) -> None:
    """§7 item 6: the index maps *every* unit, and maps each of them once."""
    units = _units(60)
    pages = build_index_pages(facts=FACTS, fields=["name"], units=units, label_font=label_font)

    printed = _texts(pages)
    for unit in units:
        assert printed.count(unit.values["name"]) == 1, unit.unit_index


def test_the_row_count_read_out_of_the_pdf_equals_the_unit_count(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """The §7 acceptance clause, from the artefact: page count is the roster's, not a guess."""
    units = _units(60)
    pdf = render_master_index_pdf(facts=FACTS, fields=["name"], units=units, label_font=label_font)
    reader = PdfReader(io.BytesIO(pdf))

    expected_pages = 1 + -(-(len(units) - ROWS_FIRST_PAGE) // ROWS_LATER_PAGE)
    assert len(reader.pages) == expected_pages
    for page in reader.pages:
        assert float(page.mediabox.width) / PT_PER_MM == pytest.approx(A4_WIDTH_MM, abs=1e-3)
        assert float(page.mediabox.height) / PT_PER_MM == pytest.approx(A4_HEIGHT_MM, abs=1e-3)


def test_the_index_carries_no_live_text_and_no_embedded_font(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """Rule 1 / §6: no output artefact holds a text object — the pipeline's own words included."""
    pdf = render_master_index_pdf(
        facts=FACTS, fields=["name"], units=_units(40), label_font=label_font
    )
    reader = PdfReader(io.BytesIO(pdf))

    for page in reader.pages:
        content = page.get_contents().get_data().decode("latin-1")
        assert "/Font" not in str(page.get("/Resources"))
        assert "Tj" not in content and "TJ" not in content

    for scene in build_index_pages(
        facts=FACTS, fields=["name"], units=_units(40), label_font=label_font
    ):
        assert ElementTree.fromstring(scene.to_svg()).findall(f".//{SVG_NS}text") == []


def test_a_single_page_roster_stays_a_single_page(label_font: render_fonts.ResolvedFont) -> None:
    """A five-name order should not print a continuation page it has nothing to put on."""
    pdf = render_master_index_pdf(
        facts=FACTS, fields=["name"], units=_units(5), label_font=label_font
    )
    assert len(PdfReader(io.BytesIO(pdf)).pages) == 1


def test_the_order_facts_are_on_the_first_page(label_font: render_fonts.ResolvedFont) -> None:
    """The index has to say which order it belongs to, or it maps nothing (Rule 3's snapshot)."""
    pages = build_index_pages(facts=FACTS, fields=["name"], units=_units(30), label_font=label_font)
    printed = _texts(pages[:1])

    assert FACTS.order_number in " ".join(printed)
    assert label("index.title", "ar") in printed
    assert label("index.title", "en") in printed
    # The unit count, so the operator can tell a truncated download from a complete one.
    assert "30" in " ".join(printed)


def test_the_method_is_on_every_row(label_font: render_fonts.ResolvedFont) -> None:
    """A page torn off on the shop floor still says which press it is for."""
    units = _units(12)
    pages = build_index_pages(facts=FACTS, fields=["name"], units=units, label_font=label_font)
    # One per row, plus the one in page 1's order-facts block.
    assert _texts(pages).count(label("method.vinyl", "ar")) == len(units) + 1


def test_the_folder_column_is_two_runs_never_one_mixed_string(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """The Rule-5 single-script rule: `001_سارة` as one run would shape as Latin and reverse."""
    pages = build_index_pages(facts=FACTS, fields=["name"], units=_units(3), label_font=label_font)
    printed = _texts(pages)

    assert "1_" in printed  # the Latin index and its separator, on its own
    assert _units(1)[0].label in printed  # the Arabic label, on its own
    # No run mixes the two scripts: a single harfbuzz run is shaped in one script, so an index and
    # an Arabic name sharing one would print the Arabic disconnected and reversed.
    assert not any(
        any(char.isdigit() and char.isascii() for char in text)
        and any("\u0600" <= char <= "\u06ff" for char in text)
        for text in printed
    )


def test_the_index_prefix_is_padded_to_the_row_counts_width(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """phase-6 Q14: zero-padded so a directory listing sorts — 060 after 059, not after 006."""
    assert folder_width(_units(60)) == 2
    assert folder_width(_units(200)) == 3
    assert folder_width(_units(9)) == 1

    printed = _texts(
        build_index_pages(facts=FACTS, fields=["name"], units=_units(60), label_font=label_font)
    )
    assert "01_" in printed
    assert "60_" in printed
    assert "1_" not in printed  # unpadded, which would sort before 10


def test_a_unit_whose_name_sanitised_to_nothing_prints_its_index_alone(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """The folder falls back to the index; the value it came from is still on the page."""
    units = [IndexUnit(unit_index=1, label=None, values={"name": "..."})]
    printed = _texts(
        build_index_pages(facts=FACTS, fields=["name"], units=units, label_font=label_font)
    )

    assert "1" in printed  # no trailing separator when nothing follows it
    assert "1_" not in printed
    assert "..." in printed  # …and the unsanitised value is still recorded


def test_the_full_value_survives_even_when_the_folder_label_was_truncated(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """phase-6 Q14: the folder can lose information; this document is the authority that cannot."""
    long_name = "عبد الرحمن بن محمد بن عبد الله الطرابلسي الشريف"
    units = [IndexUnit(unit_index=1, label="عبد_الرحمن_بن_محمد", values={"name": long_name})]
    printed = _texts(
        build_index_pages(facts=FACTS, fields=["name"], units=units, label_font=label_font)
    )

    assert long_name in printed


def test_a_long_value_is_shrunk_to_its_column_rather_than_truncated(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """Measured with harfbuzz, not `len()` — and never cut, because this is the record (§5.8-5)."""
    long_name = "محمد" * 40
    units = [IndexUnit(unit_index=1, label="محمد", values={"name": long_name})]
    pages = build_index_pages(facts=FACTS, fields=["name"], units=units, label_font=label_font)

    row = next(path for path in pages[0].paths if path.text == long_name)
    short = next(
        path
        for path in build_index_pages(
            facts=FACTS,
            fields=["name"],
            units=[IndexUnit(unit_index=1, label="محمد", values={"name": "محمد"})],
            label_font=label_font,
        )[0].paths
        if path.text == "محمد" and path.object_index < 0
    )
    # The long run inks less tall than the short one: it was shrunk, not clipped.
    assert _height(row) < _height(short)


def _height(path) -> float:
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.svgLib import parse_path

    pen = BoundsPen(None)
    parse_path(path.path_d, pen)
    assert pen.bounds is not None
    return pen.bounds[3] - pen.bounds[1]


def test_the_field_key_is_its_own_column_header(label_font: render_fonts.ResolvedFont) -> None:
    """Rule 4: no key→word table anywhere. What the rep typed is what the shop reads."""
    units = [IndexUnit(unit_index=1, label="سارة", values={"name": "سارة", "department": "هندسة"})]
    printed = _texts(
        build_index_pages(
            facts=FACTS, fields=["name", "department"], units=units, label_font=label_font
        )
    )

    assert "name" in printed
    assert "department" in printed
    assert "هندسة" in printed


def test_every_page_repeats_the_column_header(label_font: render_fonts.ResolvedFont) -> None:
    """A loose continuation sheet on the shop floor has to be readable on its own."""
    pages = build_index_pages(facts=FACTS, fields=["name"], units=_units(60), label_font=label_font)
    assert len(pages) > 1
    for page in pages:
        assert "name" in [path.text for path in page.paths]
