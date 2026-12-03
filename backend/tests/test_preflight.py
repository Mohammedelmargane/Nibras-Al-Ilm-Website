"""§9 artwork preflight — the six checks and the admin preview (SPEC §9, §13.3, §13.5).

Every fixture is **built here, at test time**, from reportlab / Pillow / cairosvg. No binary blob
is checked into the repo, for the same reason ``test_artworktype.py`` builds its bytes: a fixture
you cannot read is a fixture nobody can tell is still testing what its name claims.

Three invariants this file exists to hold, beyond the individual checks:

1. **A truncated file is the only thing that blocks.** §9 is explicit — *"warnings, not hard blocks,
   except for corrupt or unreadable files"* — and that is asserted as a property over the whole
   fixture matrix, not as one happy case. A future check that decides to refuse something fails
   here.
2. **Every result carries exactly six findings, one per code.** A check a format cannot answer says
   ``not_checked`` and why. Silence would read as a clean bill of health, which is precisely the
   failure phase-7 Q5 names.
3. **The thresholds are rows, not constants** (Rule 4). Flipping ``upload.warn_dpi`` flips the
   verdict on bytes that did not change.
"""

from __future__ import annotations

import json
from io import BytesIO

import pytest
from app.core.artworktype import sniff_artwork
from app.core.storage import LocalStorageBackend, is_public_key
from app.models.setting import Setting
from app.services import preflight
from app.services.preflight import (
    ALL_CHECKS,
    CHECK_BLEED,
    CHECK_COLOUR_MODE,
    CHECK_DPI,
    CHECK_FONTS,
    CHECK_PAGE_COUNT,
    CHECK_TRANSPARENCY,
    COLOUR_CMYK,
    COLOUR_GRAY,
    COLOUR_RGB,
    SEVERITY_NOT_CHECKED,
    SEVERITY_OK,
    SEVERITY_WARN,
    CorruptArtwork,
    read_profile,
    run_checks,
)
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as pdfcanvas
from sqlalchemy.ext.asyncio import AsyncSession

# A4 in points and in millimetres — the ordered size every DPI assertion below is stated against.
A4_PT = (595.275590551181, 841.8897637795275)
A4_MM = (210.0, 297.0)
A3_MM = (297.0, 420.0)


# --- Fixture builders ---------------------------------------------------------------------------


def _pdf(
    *,
    pagesize: tuple[float, float] = A4_PT,
    image: Image.Image | None = None,
    image_mm: tuple[float, float] | None = None,
    text: bool = False,
    alpha: float | None = None,
    pages: int = 1,
    cmyk_fill: bool = False,
) -> bytes:
    """A PDF carrying exactly the features one test needs, and nothing else."""
    buffer = BytesIO()
    canvas = pdfcanvas.Canvas(buffer, pagesize=pagesize)
    for _ in range(pages):
        if alpha is not None:
            canvas.setFillAlpha(alpha)
        if cmyk_fill:
            canvas.setFillColorCMYK(0, 0, 0, 1)
            canvas.rect(20, 20, 100, 100, fill=1, stroke=0)
        if image is not None:
            width_mm, height_mm = image_mm or (100.0, 100.0)
            canvas.drawImage(
                ImageReader(image),
                20,
                20,
                width=width_mm * 72.0 / 25.4,
                height=height_mm * 72.0 / 25.4,
            )
        if text:
            canvas.setFont("Helvetica", 12)
            canvas.drawString(50, 400, "graduation")
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def _png(size: tuple[int, int], mode: str = "RGB") -> bytes:
    buffer = BytesIO()
    Image.new(mode, size, 0 if mode in ("L", "1") else None).save(buffer, format="PNG")
    return buffer.getvalue()


def _tiff(size: tuple[int, int], mode: str = "CMYK", frames: int = 1) -> bytes:
    image = Image.new(mode, size)
    buffer = BytesIO()
    if frames > 1:
        image.save(buffer, format="TIFF", save_all=True, append_images=[image] * (frames - 1))
    else:
        image.save(buffer, format="TIFF")
    return buffer.getvalue()


SVG_PLAIN = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm">'
    b'<rect width="100" height="50" fill="#c00"/></svg>'
)
SVG_WITH_TEXT = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm">'
    b'<text x="10" y="20" font-family="Cairo">\xd8\xaa\xd8\xae\xd8\xb1\xd8\xac</text></svg>'
)
SVG_TRANSPARENT = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm">'
    b'<rect width="100" height="50" fill="#c00" opacity="0.4"/></svg>'
)

EPS_CMYK = (
    b"%!PS-Adobe-3.0 EPSF-3.0\n"
    b"%%BoundingBox: 0 0 595 842\n"
    b"%%Pages: 1\n"
    b"%%DocumentProcessColors: Cyan Magenta Yellow Black\n"
    b"%%DocumentNeededFonts: Helvetica\n"
    b"%%EndComments\n"
    b"showpage\n"
)


def _sniffed(data: bytes, filename: str | None = None):
    sniffed = sniff_artwork(data, filename=filename)
    assert sniffed is not None, "fixture did not sniff as an accepted format"
    return sniffed


def _profile(data: bytes, filename: str | None = None):
    return read_profile(data, _sniffed(data, filename))


def _findings(
    data: bytes,
    *,
    ordered: tuple[float, float] | None = A4_MM,
    warn_dpi: float = 300.0,
    expected_pages: int = 1,
) -> dict[str, preflight.PreflightFinding]:
    findings = run_checks(
        _profile(data),
        ordered_size=ordered,
        warn_dpi=warn_dpi,
        expected_pages=expected_pages,
    )
    return {finding.code: finding for finding in findings}


# --- The shape of every result --------------------------------------------------------------


# One of each accepted format, so the invariants below are asserted across the whole matrix rather
# than on whichever one a later reader happens to look at.
ALL_FIXTURES: dict[str, bytes] = {
    "pdf_vector": _pdf(text=True),
    "pdf_raster": _pdf(image=Image.new("RGB", (300, 200)), image_mm=(100.0, 66.0)),
    "png": _png((1200, 900)),
    "png_alpha": _png((1200, 900), mode="RGBA"),
    "tiff_cmyk": _tiff((2480, 3508)),
    "svg": SVG_PLAIN,
    "svg_text": SVG_WITH_TEXT,
    "eps": EPS_CMYK,
}


@pytest.mark.parametrize("name", sorted(ALL_FIXTURES))
def test_every_result_carries_one_finding_per_check(name: str) -> None:
    """Q5's rule: a check that cannot run says so. A short list would read as "all clear"."""
    findings = run_checks(
        _profile(ALL_FIXTURES[name]),
        ordered_size=A4_MM,
        warn_dpi=300.0,
        expected_pages=1,
    )
    assert tuple(finding.code for finding in findings) == ALL_CHECKS
    assert len(findings) == len(ALL_CHECKS) == 6


@pytest.mark.parametrize("name", sorted(ALL_FIXTURES))
def test_nothing_but_a_corrupt_file_can_block(name: str) -> None:
    """§9: results are advisory. There is no severity here that refuses a file."""
    findings = run_checks(
        _profile(ALL_FIXTURES[name]),
        ordered_size=A4_MM,
        warn_dpi=300.0,
        expected_pages=1,
    )
    assert {finding.severity for finding in findings} <= {
        SEVERITY_OK,
        SEVERITY_WARN,
        SEVERITY_NOT_CHECKED,
    }


@pytest.mark.parametrize("name", sorted(ALL_FIXTURES))
def test_a_not_checked_finding_always_says_why(name: str) -> None:
    """ "Not checked" with no reason is the same silence, one level in."""
    for finding in run_checks(
        _profile(ALL_FIXTURES[name]), ordered_size=A4_MM, warn_dpi=300.0, expected_pages=1
    ):
        if finding.severity == SEVERITY_NOT_CHECKED:
            assert finding.detail.get("reason"), f"{finding.code} is silent about why"


# --- The one hard block ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_pdf(text=True)[:200], id="truncated_pdf"),
        pytest.param(_png((100, 100))[:60], id="truncated_png"),
        pytest.param(_png((100, 100))[:-4], id="png_missing_its_end"),
        pytest.param(b"%PDF-1.7\n" + b"\x00" * 400, id="pdf_header_only"),
    ],
)
def test_a_corrupt_file_is_the_only_refusal(data: bytes) -> None:
    sniffed = sniff_artwork(data)
    assert sniffed is not None, "these still sniff as their format — the header survives"
    with pytest.raises(CorruptArtwork):
        read_profile(data, sniffed)


def test_a_truncated_tiff_is_a_known_gap_not_a_guarantee() -> None:
    """TIFF has no terminator, so an interrupted upload of one is not caught by the O(1) check.

    Asserted rather than left implicit: this module claims to catch corrupt files, and the one
    format where that claim is weaker should fail this test the day someone strengthens it, so the
    docstring and the code cannot drift apart silently.
    """
    truncated = _tiff((400, 300))[:-200]
    profile = read_profile(truncated, _sniffed(truncated))
    assert profile.format == "tiff"
    # It does surface — as no preview, which is what the admin view actually shows.
    assert preflight.render_thumbnail(truncated, profile, max_px=128) is None


def test_a_corrupt_file_carries_the_machine_code() -> None:
    """§13.1: a specific, translatable code, never a bare traceback."""
    assert CorruptArtwork.code == "preflight.corrupt"


# --- Effective DPI at the ordered size ----------------------------------------------------------


def test_a_96_dpi_raster_at_the_ordered_size_warns_with_both_numbers() -> None:
    """The task's headline case: the warning must name the actual and the required figure."""
    # 794 px across 210 mm is 96 DPI — the screen-resolution export customers actually bring.
    finding = _findings(_png((794, 1123)))[CHECK_DPI]
    assert finding.severity == SEVERITY_WARN
    assert round(finding.detail["dpi"]) == 96
    assert finding.detail["required"] == 300.0
    assert finding.detail["ordered_width_mm"] == 210.0


def test_a_300_dpi_raster_at_the_ordered_size_passes() -> None:
    finding = _findings(_tiff((2480, 3508)))[CHECK_DPI]
    assert finding.severity == SEVERITY_OK
    assert round(finding.detail["dpi"]) == 300


def test_the_same_file_fails_at_a_larger_ordered_size() -> None:
    """§9's DPI rule is about the *pairing*, which is why the verdict is never frozen at upload."""
    data = _tiff((2480, 3508))
    assert _findings(data, ordered=A4_MM)[CHECK_DPI].severity == SEVERITY_OK
    assert _findings(data, ordered=A3_MM)[CHECK_DPI].severity == SEVERITY_WARN


def test_the_worse_axis_is_the_reported_one() -> None:
    """A placement stretched more in one direction is only as sharp as its worst axis."""
    # Plenty of pixels across, far too few down.
    finding = _findings(_png((4000, 400)))[CHECK_DPI]
    assert finding.severity == SEVERITY_WARN
    assert finding.detail["dpi"] < 100


def test_an_embedded_raster_in_a_pdf_is_measured_at_its_drawn_size() -> None:
    """The content-stream CTM walk: 300 px drawn across 100 mm is 76 DPI, not 300."""
    data = _pdf(image=Image.new("RGB", (300, 200)), image_mm=(100.0, 66.0))
    profile = _profile(data)
    assert len(profile.rasters) == 1
    assert profile.rasters[0].width_px == 300
    assert round(profile.rasters[0].drawn_width_mm) == 100
    finding = _findings(data)[CHECK_DPI]
    assert finding.severity == SEVERITY_WARN
    assert round(finding.detail["dpi"]) == 76


def test_a_pdf_ordered_larger_than_its_page_loses_that_scale_in_dpi() -> None:
    """Scaling a page up to fill a bigger sheet divides every bitmap's resolution by the factor."""
    # A high-resolution image on an A4 page, then ordered at A3 — a √2 enlargement.
    data = _pdf(image=Image.new("RGB", (2400, 1600)), image_mm=(100.0, 66.0))
    at_a4 = _findings(data, ordered=A4_MM)[CHECK_DPI]
    at_a3 = _findings(data, ordered=A3_MM)[CHECK_DPI]
    assert at_a3.detail["page_scale"] > 1.0
    assert at_a3.detail["dpi"] < at_a4.detail["dpi"]


def test_a_pure_vector_pdf_is_sharp_at_any_size() -> None:
    finding = _findings(_pdf(text=True), ordered=A3_MM)[CHECK_DPI]
    assert finding.severity == SEVERITY_OK
    assert finding.detail["vector"] is True


def test_without_an_ordered_size_the_dpi_check_says_so() -> None:
    """A customer may upload before choosing a size; inventing a sheet would be a lie."""
    finding = _findings(_png((794, 1123)), ordered=None)[CHECK_DPI]
    assert finding.severity == SEVERITY_NOT_CHECKED
    assert finding.detail["reason"] == "no_ordered_size"


def test_an_svg_embedding_a_bitmap_is_not_reported_as_resolution_independent() -> None:
    """ "Vector, therefore fine" would be the exact false clean bill of health Q5 forbids."""
    svg = (
        b'<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm">'
        b'<image href="data:image/png;base64,iVBORw0KGgo=" width="50" height="50"/></svg>'
    )
    finding = _findings(svg)[CHECK_DPI]
    assert finding.severity == SEVERITY_NOT_CHECKED
    assert finding.detail["reason"] == "format_not_supported"


def test_eps_cannot_be_measured_for_dpi() -> None:
    """Reading the PostScript body would need Ghostscript — the dependency D11 declined."""
    finding = _findings(EPS_CMYK)[CHECK_DPI]
    assert finding.severity == SEVERITY_NOT_CHECKED


# --- Colour mode --------------------------------------------------------------------------------


def test_a_cmyk_pdf_produces_no_colour_warning() -> None:
    finding = _findings(_pdf(cmyk_fill=True))[CHECK_COLOUR_MODE]
    assert finding.severity == SEVERITY_OK
    assert finding.detail["mode"] in (COLOUR_CMYK, COLOUR_GRAY)


def test_an_rgb_pdf_does() -> None:
    finding = _findings(_pdf(image=Image.new("RGB", (2400, 1600))))[CHECK_COLOUR_MODE]
    assert finding.severity == SEVERITY_WARN
    assert finding.detail["mode"] == COLOUR_RGB


def test_a_cmyk_tiff_passes_and_an_rgb_png_warns() -> None:
    assert _findings(_tiff((2480, 3508)))[CHECK_COLOUR_MODE].severity == SEVERITY_OK
    assert _findings(_png((2480, 3508)))[CHECK_COLOUR_MODE].severity == SEVERITY_WARN


def test_a_grayscale_raster_is_not_warned_about() -> None:
    """Gray separates cleanly to black; warning on it would be noise a shop learns to ignore."""
    finding = _findings(_png((2480, 3508), mode="L"))[CHECK_COLOUR_MODE]
    assert finding.severity == SEVERITY_OK
    assert finding.detail["mode"] == COLOUR_GRAY


def test_svg_is_always_rgb_and_says_so() -> None:
    """SVG has no CMYK syntax at all, so the conversion warning is always the honest answer."""
    finding = _findings(SVG_PLAIN)[CHECK_COLOUR_MODE]
    assert finding.severity == SEVERITY_WARN
    assert finding.detail["mode"] == COLOUR_RGB


def test_eps_colour_comes_from_its_dsc_header() -> None:
    finding = _findings(EPS_CMYK)[CHECK_COLOUR_MODE]
    assert finding.severity == SEVERITY_OK
    assert finding.detail["mode"] == COLOUR_CMYK


def test_an_eps_declaring_no_colours_is_not_checked_rather_than_passed() -> None:
    eps = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 595 842\n%%EndComments\nshowpage\n"
    assert _findings(eps)[CHECK_COLOUR_MODE].severity == SEVERITY_NOT_CHECKED


# --- Bleed --------------------------------------------------------------------------------------


def test_a_pdf_with_no_trim_box_warns_about_bleed() -> None:
    finding = _findings(_pdf(text=True))[CHECK_BLEED]
    assert finding.severity == SEVERITY_WARN
    assert finding.detail["bleed_mm"] == 0.0


def _with_trimbox(data: bytes, inset_mm: float) -> bytes:
    """Inset a /TrimBox from the MediaBox — which is exactly what a bleed *is*."""
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, FloatObject, NameObject

    writer = PdfWriter(clone_from=BytesIO(data))
    inset = inset_mm * 72.0 / 25.4
    writer.pages[0][NameObject("/TrimBox")] = ArrayObject(
        [
            FloatObject(inset),
            FloatObject(inset),
            FloatObject(A4_PT[0] - inset),
            FloatObject(A4_PT[1] - inset),
        ]
    )
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_trim_box_inside_the_media_box_is_bleed() -> None:
    # 3 mm, the trade standard the customer is being asked for.
    finding = _findings(_with_trimbox(_pdf(text=True), 3.0))[CHECK_BLEED]
    assert finding.severity == SEVERITY_OK
    assert round(finding.detail["bleed_mm"]) == 3


@pytest.mark.parametrize("data", [_png((100, 100)), SVG_PLAIN, EPS_CMYK])
def test_a_format_with_no_trim_information_says_not_checked(data: bytes) -> None:
    """A raster carries no trim box, so "no bleed" would be an assertion nobody measured."""
    finding = _findings(data)[CHECK_BLEED]
    assert finding.severity == SEVERITY_NOT_CHECKED
    assert finding.detail["reason"] == "format_not_supported"


# --- Fonts --------------------------------------------------------------------------------------


def test_a_standard_14_font_is_reported_as_not_embedded() -> None:
    """Helvetica carries no descriptor: the RIP substitutes, and the line breaks move."""
    finding = _findings(_pdf(text=True))[CHECK_FONTS]
    assert finding.severity == SEVERITY_WARN
    assert finding.detail["missing_count"] == 1
    # Named as a person writes it — this string goes straight into the customer's warning, so a
    # raw `/Helvetica` name object or an `ABCDEF+` subset prefix would reach them as-is.
    assert finding.detail["missing"] == ["Helvetica"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/Helvetica", "Helvetica"),
        ("/ABCDEF+Cairo-Bold", "Cairo-Bold"),
        ("/Amiri", "Amiri"),
    ],
)
def test_a_font_name_is_cleaned_before_the_customer_reads_it(raw: str, expected: str) -> None:
    assert preflight._font_name(raw) == expected


def test_a_document_with_no_fonts_at_all_passes_the_font_check() -> None:
    """Nothing can go missing. That is an `ok`, not an unknown — and `checkable` is what says so.

    Stated against a profile rather than a fixture because reportlab writes an ``/F1`` Helvetica
    resource into every PDF it produces, whether or not anything draws text, so "a PDF carrying no
    fonts" is not a document this test can build.
    """
    profile = preflight.ArtworkProfile.from_dict(
        {"format": "pdf", "checkable": list(ALL_CHECKS), "fonts": []}
    )
    finding = {
        f.code: f for f in run_checks(profile, ordered_size=A4_MM, warn_dpi=300.0, expected_pages=1)
    }[CHECK_FONTS]
    assert finding.severity == SEVERITY_OK
    assert finding.detail["total"] == 0


def test_a_raster_passes_the_font_check_because_its_text_is_already_pixels() -> None:
    finding = _findings(_png((2480, 3508)))[CHECK_FONTS]
    assert finding.severity == SEVERITY_OK


def test_live_text_in_an_svg_warns_and_a_plain_svg_does_not() -> None:
    assert _findings(SVG_WITH_TEXT)[CHECK_FONTS].severity == SEVERITY_WARN
    assert _findings(SVG_PLAIN)[CHECK_FONTS].severity == SEVERITY_OK


def test_an_svg_can_never_carry_its_own_face_so_live_text_always_warns() -> None:
    """The only route to an embedded face is `@font-face` in a `<style>`, which T2 refuses.

    Pinned from the T2 side too, so that if `svgclipart.ACTIVE_TAGS` ever stops listing `<style>`,
    this file says that the font reader now has a case it does not handle.
    """
    from app.core.artworktype import UnsafeArtwork
    from app.core.svgclipart import ACTIVE_TAGS

    assert "style" in ACTIVE_TAGS
    svg = (
        b'<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm">'
        b"<style>@font-face{font-family:Cairo;src:url(data:font/woff2;base64,AA==)}</style>"
        b'<text x="1" y="2">\xd8\xaa</text></svg>'
    )
    with pytest.raises(UnsafeArtwork):
        sniff_artwork(svg)


def test_eps_font_declarations_are_read_from_the_dsc_header() -> None:
    finding = _findings(EPS_CMYK)[CHECK_FONTS]
    assert finding.severity == SEVERITY_WARN
    assert finding.detail["missing"] == ["Helvetica"]


def test_an_eps_supplying_its_font_passes() -> None:
    eps = EPS_CMYK.replace(
        b"%%DocumentNeededFonts: Helvetica", b"%%DocumentSuppliedFonts: Cairo-Bold"
    )
    assert _findings(eps)[CHECK_FONTS].severity == SEVERITY_OK


# --- Transparency --------------------------------------------------------------------------------


def test_a_pdf_with_constant_alpha_warns() -> None:
    finding = _findings(_pdf(text=True, alpha=0.5))[CHECK_TRANSPARENCY]
    assert finding.severity == SEVERITY_WARN
    assert finding.detail["present"] is True


def test_an_opaque_pdf_does_not() -> None:
    assert _findings(_pdf(text=True))[CHECK_TRANSPARENCY].severity == SEVERITY_OK


def test_an_alpha_png_warns_and_an_rgb_one_does_not() -> None:
    assert _findings(_png((100, 100), mode="RGBA"))[CHECK_TRANSPARENCY].severity == SEVERITY_WARN
    assert _findings(_png((100, 100)))[CHECK_TRANSPARENCY].severity == SEVERITY_OK


def test_an_svg_opacity_attribute_warns() -> None:
    assert _findings(SVG_TRANSPARENT)[CHECK_TRANSPARENCY].severity == SEVERITY_WARN
    assert _findings(SVG_PLAIN)[CHECK_TRANSPARENCY].severity == SEVERITY_OK


def test_eps_transparency_cannot_be_read_from_the_header() -> None:
    assert _findings(EPS_CMYK)[CHECK_TRANSPARENCY].severity == SEVERITY_NOT_CHECKED


# --- Page count -----------------------------------------------------------------------------------


def test_a_three_page_pdf_against_a_one_page_expectation_warns() -> None:
    finding = _findings(_pdf(text=True, pages=3))[CHECK_PAGE_COUNT]
    assert finding.severity == SEVERITY_WARN
    assert finding.detail == {"pages": 3, "expected": 1}


def test_a_one_page_pdf_passes() -> None:
    assert _findings(_pdf(text=True))[CHECK_PAGE_COUNT].severity == SEVERITY_OK


def test_the_expectation_is_a_parameter_not_a_constant() -> None:
    """A shop printing a folded programme sets the row to 4 and the same file stops warning."""
    data = _pdf(text=True, pages=3)
    assert _findings(data, expected_pages=3)[CHECK_PAGE_COUNT].severity == SEVERITY_OK


def test_a_multi_page_tiff_is_counted() -> None:
    finding = _findings(_tiff((100, 100), frames=3))[CHECK_PAGE_COUNT]
    assert finding.severity == SEVERITY_WARN
    assert finding.detail["pages"] == 3


def test_an_svg_is_always_one_page() -> None:
    assert _findings(SVG_PLAIN)[CHECK_PAGE_COUNT].detail["pages"] == 1


# --- The profile itself ---------------------------------------------------------------------------


def test_a_pdf_page_size_is_read_in_millimetres() -> None:
    profile = _profile(_pdf(text=True))
    assert round(profile.page_width_mm or 0) == 210
    assert round(profile.page_height_mm or 0) == 297


def test_an_ai_file_profiles_as_the_pdf_it_is() -> None:
    """phase-7 D8: a modern .ai IS a PDF, so every check works on it unchanged."""
    data = _pdf(text=True)
    sniffed = _sniffed(data, filename="poster.ai")
    assert sniffed.label == "ai"
    assert read_profile(data, sniffed).format == "pdf"


def test_a_profile_survives_a_round_trip_through_jsonb() -> None:
    """`findings_for` rebuilds from the stored record, so the record must be lossless enough."""
    original = _profile(_pdf(image=Image.new("RGB", (300, 200)), image_mm=(100.0, 66.0), text=True))
    restored = preflight.ArtworkProfile.from_dict(json.loads(json.dumps(original.as_dict())))
    assert restored == original


def test_an_older_record_missing_fields_still_yields_findings() -> None:
    """A record written before a field existed must not raise inside a checkout."""
    restored = preflight.ArtworkProfile.from_dict({"format": "pdf"})
    findings = run_checks(restored, ordered_size=A4_MM, warn_dpi=300.0, expected_pages=1)
    assert len(findings) == len(ALL_CHECKS)
    assert all(finding.severity == SEVERITY_NOT_CHECKED for finding in findings)


# --- The preview (§9, §13.3, §13.5, D11) ---------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "data"),
    [("png", _png((2000, 1500))), ("tiff", _tiff((800, 600))), ("svg", SVG_PLAIN)],
)
def test_a_preview_is_produced_and_bounded(name: str, data: bytes) -> None:
    rendered = preflight.render_thumbnail(data, _profile(data), max_px=256)
    assert rendered is not None
    with Image.open(BytesIO(rendered)) as image:
        assert image.format == "PNG"
        assert max(image.size) <= 256


def test_a_cmyk_raster_previews_as_a_displayable_png() -> None:
    """A CMYK TIFF cannot be written as a browser-displayable PNG without conversion."""
    data = _tiff((400, 300))
    rendered = preflight.render_thumbnail(data, _profile(data), max_px=256)
    assert rendered is not None
    with Image.open(BytesIO(rendered)) as image:
        assert image.mode in ("RGB", "RGBA")


@pytest.mark.parametrize(("name", "data"), [("pdf", _pdf(text=True)), ("eps", EPS_CMYK)])
def test_pdf_and_eps_produce_no_preview(name: str, data: bytes) -> None:
    """phase-7 D11. Rasterising either needs a dependency the product owner declined."""
    assert preflight.render_thumbnail(data, _profile(data), max_px=256) is None


def test_the_preview_prefix_is_not_publicly_reachable() -> None:
    """§13.5: a preview of a customer's print file is their artwork, not a public object."""
    assert not is_public_key(f"{preflight.THUMBNAIL_PREFIX}/abc123.png")


# --- The service entry points (DB) -------------------------------------------------------------


@pytest.mark.db
async def test_preflight_artwork_stores_the_preview_and_returns_the_record(
    db_session: AsyncSession, tmp_path
) -> None:
    storage = LocalStorageBackend(root=str(tmp_path), base_url="http://testserver/media")
    data = _png((794, 1123))
    record = await preflight.preflight_artwork(
        db_session, data, _sniffed(data), storage=storage, ordered=A4_MM
    )

    assert record["kind"] == "artwork"
    assert record["format"] == "png"
    assert record["checked_at_size"] == {"width_mm": 210.0, "height_mm": 297.0}
    assert len(record["findings"]) == len(ALL_CHECKS)

    thumbnail = record["thumbnail"]
    assert thumbnail["status"] == "stored"
    # §13.3: a URL and a key, never the bytes.
    assert thumbnail["storage_key"].startswith(f"{preflight.THUMBNAIL_PREFIX}/")
    assert "base64" not in json.dumps(record)
    assert storage.exists(thumbnail["storage_key"])


@pytest.mark.db
async def test_a_pdf_record_says_why_it_has_no_preview(db_session: AsyncSession, tmp_path) -> None:
    storage = LocalStorageBackend(root=str(tmp_path), base_url="http://testserver/media")
    data = _pdf(text=True)
    record = await preflight.preflight_artwork(
        db_session, data, _sniffed(data), storage=storage, ordered=A4_MM
    )
    assert record["thumbnail"] == {
        "status": "unavailable",
        "reason": "no_rasterizer_for_format",
    }


@pytest.mark.db
async def test_the_dpi_threshold_comes_from_a_setting_row(
    db_session: AsyncSession, tmp_path
) -> None:
    """Rule 4: the same bytes, a different row, a different verdict — with no deploy."""
    storage = LocalStorageBackend(root=str(tmp_path), base_url="http://testserver/media")
    data = _png((794, 1123))  # 96 DPI at A4

    default = await preflight.preflight_artwork(
        db_session, data, _sniffed(data), storage=storage, ordered=A4_MM
    )
    assert _by_code(default)[CHECK_DPI]["severity"] == SEVERITY_WARN

    db_session.add(Setting(key=preflight.WARN_DPI_SETTING, value="72", description="test"))
    await db_session.flush()

    relaxed = await preflight.preflight_artwork(
        db_session, data, _sniffed(data), storage=storage, ordered=A4_MM
    )
    assert _by_code(relaxed)[CHECK_DPI]["severity"] == SEVERITY_OK
    assert _by_code(relaxed)[CHECK_DPI]["detail"]["required"] == 72.0


@pytest.mark.db
async def test_a_malformed_threshold_row_falls_back_rather_than_raising(
    db_session: AsyncSession,
) -> None:
    """A fat-fingered row must narrow nothing and take nothing offline."""
    db_session.add(Setting(key=preflight.WARN_DPI_SETTING, value="not a number", description="x"))
    db_session.add(Setting(key=preflight.EXPECTED_PAGES_SETTING, value="0", description="x"))
    await db_session.flush()
    assert await preflight.warn_dpi(db_session) == 300.0
    assert await preflight.expected_pages(db_session) == 1


@pytest.mark.db
async def test_findings_are_recomputed_against_the_size_actually_ordered(
    db_session: AsyncSession, tmp_path
) -> None:
    """The `report_for` precedent: the verdict was never the file's property."""
    from app.models.asset import UploadedAsset

    storage = LocalStorageBackend(root=str(tmp_path), base_url="http://testserver/media")
    data = _tiff((2480, 3508))  # 300 DPI at A4, short of it at A3
    record = await preflight.preflight_artwork(
        db_session, data, _sniffed(data), storage=storage, ordered=A4_MM
    )
    asset = UploadedAsset(
        original_filename="poster.tif",
        stored_url="http://testserver/media/artwork/x.tif",
        storage_key="artwork/x.tif",
        mime="image/tiff",
        size_bytes=len(data),
        preflight_result=record,
    )

    at_a4 = {f.code: f for f in await preflight.findings_for(db_session, asset, ordered=A4_MM)}
    at_a3 = {f.code: f for f in await preflight.findings_for(db_session, asset, ordered=A3_MM)}
    assert at_a4[CHECK_DPI].severity == SEVERITY_OK
    assert at_a3[CHECK_DPI].severity == SEVERITY_WARN


@pytest.mark.db
async def test_findings_for_refuses_an_asset_with_no_artwork_record(
    db_session: AsyncSession,
) -> None:
    """A §5.7 image asset is not a §9 print file, and must not be reported as clean."""
    from app.models.asset import UploadedAsset

    asset = UploadedAsset(
        original_filename="logo.png",
        stored_url="http://testserver/media/assets/x.png",
        storage_key="assets/x.png",
        mime="image/png",
        size_bytes=10,
        preflight_result={"kind": "image_dpi", "width_px": 100, "height_px": 100},
    )
    with pytest.raises(CorruptArtwork):
        await preflight.findings_for(db_session, asset, ordered=A4_MM)


def _by_code(record: dict) -> dict[str, dict]:
    return {finding["code"]: finding for finding in record["findings"]}


# --- The ordered size is data (Rule 4, D12) -----------------------------------------------------


class _Variant:
    def __init__(self, attributes: object) -> None:
        self.attributes = attributes


def test_the_ordered_size_is_read_off_the_variant() -> None:
    variant = _Variant({"size_en": "A4", "width_mm": 210, "height_mm": 297})
    assert preflight.ordered_size(variant) == (210.0, 297.0)


@pytest.mark.parametrize(
    "attributes",
    [
        pytest.param({"size_en": "Black"}, id="no_dimensions"),
        pytest.param({"width_mm": 210}, id="one_dimension"),
        pytest.param({"width_mm": 0, "height_mm": 297}, id="degenerate"),
        pytest.param({"width_mm": "wide", "height_mm": 297}, id="not_a_number"),
        pytest.param(None, id="no_attributes"),
    ],
)
def test_a_variant_without_usable_dimensions_yields_none(attributes: object) -> None:
    """Every stole and colour variant in the catalogue takes this path; it is not an error."""
    assert preflight.ordered_size(_Variant(attributes)) is None


def test_no_variant_at_all_yields_none() -> None:
    assert preflight.ordered_size(None) is None
