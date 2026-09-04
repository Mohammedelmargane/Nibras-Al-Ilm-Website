"""§9 artwork sniffing and the accepted-type/size configuration (SPEC §9, §13.6, Rule 4).

Two halves, matching the two modules under test.

:mod:`app.core.artworktype` answers *what a byte string is*, from its content only. The tests that
matter most here are the ones where the filename and the bytes **disagree**, because that is the
whole of §13.6: a PNG renamed ``.eps`` is a PNG, and a ZIP renamed ``.pdf`` is nothing we accept.
The one filename read in the module — the ``.ai`` display label — is pinned from both directions:
it must appear on PDF bytes, and it must **not** appear on anything else.

:mod:`app.services.artwork` answers *what this shop accepts*, from a ``Setting`` row (Rule 4). The
tests pin the fallback direction as deliberately as the row itself: a missing or unparseable row
means "nobody has narrowed the list", not "accept nothing" — which would silently take the upload
product offline the first time someone fat-fingered a value.
"""

from __future__ import annotations

from io import BytesIO

import pytest
from app.core.artworktype import (
    ALL_FORMATS,
    UnsafeArtwork,
    sniff_artwork,
)
from app.models.setting import Setting
from app.services import artwork as artwork_service
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

# --- Fixtures: the smallest bytes that are honestly each format ------------------------------

# A PDF's identity is its header; the rest of a real document adds nothing the sniffer reads.
PDF = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
# A modern .ai IS this — a PDF with a private Illustrator block further in (phase-7 D8).
AI = b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n% Adobe Illustrator (R) 27.0\n"
EPS = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 200 100\nshowpage\n"
# The DOS-wrapped EPS: a four-byte sentinel, then offsets into the PostScript section.
EPS_DOS = b"\xc5\xd0\xd3\xc6" + b"\x00" * 26
TIFF_LE = b"II\x2a\x00" + b"\x08\x00\x00\x00"
TIFF_BE = b"MM\x00\x2a" + b"\x00\x00\x00\x08"
# BigTIFF (version 43) — readable by nothing in the stack, so deliberately not accepted.
BIGTIFF_LE = b"II\x2b\x00" + b"\x08\x00\x00\x00"
ZIP = b"PK\x03\x04" + b"\x14\x00\x00\x00"

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50">'
    b'<rect width="10" height="10"/></svg>'
)


def _raster(fmt: str) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (4, 4), "white").save(buffer, format=fmt)
    return buffer.getvalue()


PNG = _raster("PNG")
JPG = _raster("JPEG")
GIF = _raster("GIF")
WEBP = _raster("WEBP")


# --- Half one: identity ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "expected_format", "expected_content_type"),
    [
        (PDF, "pdf", "application/pdf"),
        (AI, "pdf", "application/pdf"),
        (EPS, "eps", "application/postscript"),
        (EPS_DOS, "eps", "application/postscript"),
        (PNG, "png", "image/png"),
        (JPG, "jpg", "image/jpeg"),
        (SVG, "svg", "image/svg+xml"),
        (TIFF_LE, "tiff", "image/tiff"),
        (TIFF_BE, "tiff", "image/tiff"),
    ],
)
def test_one_fixture_per_accepted_format_sniffs_correctly(
    data: bytes, expected_format: str, expected_content_type: str
) -> None:
    sniffed = sniff_artwork(data)
    assert sniffed is not None
    assert sniffed.format == expected_format
    assert sniffed.content_type == expected_content_type


def test_every_format_the_seed_offers_has_a_predicate() -> None:
    # `upload.accepted_types` seeds `ALL_FORMATS`; a code in that list with nothing able to sniff it
    # would be a format the shop offers and the server can never recognise.
    sniffable = {
        sniff_artwork(data).format  # type: ignore[union-attr]
        for data in (PDF, EPS, PNG, JPG, SVG, TIFF_LE)
    }
    assert sniffable == set(ALL_FORMATS)


@pytest.mark.parametrize("data", [ZIP, BIGTIFF_LE, GIF, WEBP, b"", b"just some text\n"])
def test_unaccepted_bytes_sniff_to_none(data: bytes) -> None:
    # GIF and WebP are accepted by `core.imagetype` for configurator photos; §9 names neither, so
    # they must not ride in through the shared raster seam.
    assert sniff_artwork(data) is None


def test_a_zip_named_pdf_is_still_refused() -> None:
    # §13.6's headline case: the name says PDF, the bytes say ZIP, the bytes win.
    assert sniff_artwork(ZIP, filename="artwork.pdf") is None


def test_a_png_renamed_eps_sniffs_as_png() -> None:
    sniffed = sniff_artwork(PNG, filename="artwork.eps")
    assert sniffed is not None
    assert sniffed.format == "png"
    assert sniffed.content_type == "image/png"
    assert sniffed.extension == "png"


def test_pdf_bytes_under_an_ai_name_are_labelled_ai() -> None:
    # D8: the label is the ONLY thing the filename may set, and only on bytes already sniffed PDF.
    sniffed = sniff_artwork(AI, filename="logo.AI")
    assert sniffed is not None
    assert sniffed.format == "pdf"
    assert sniffed.content_type == "application/pdf"
    assert sniffed.extension == "pdf"
    assert sniffed.label == "ai"


def test_pdf_bytes_under_a_pdf_name_are_labelled_pdf() -> None:
    sniffed = sniff_artwork(PDF, filename="poster.pdf")
    assert sniffed is not None
    assert sniffed.label == "pdf"


def test_a_png_renamed_ai_keeps_its_own_label() -> None:
    # The other direction of D8: the label can never promote bytes that are not a PDF.
    sniffed = sniff_artwork(PNG, filename="logo.ai")
    assert sniffed is not None
    assert sniffed.format == "png"
    assert sniffed.label == "png"


# --- Half two: the SVG gate --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("document", "reason"),
    [
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            "active_content",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"><rect onload="alert(1)"/></svg>',
            "active_content",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"><a href="javascript:alert(1)">x</a></svg>',
            "active_content",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
            "active_content",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>@import url(http://x/)</style></svg>',
            "active_content",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            b'<image xlink:href="http://evil.test/pixel.png"/></svg>',
            "external_reference",
        ),
        (
            b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY lol "ha">]>'
            b'<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>',
            "entity",
        ),
    ],
)
def test_an_svg_that_can_execute_or_fetch_is_refused(document: bytes, reason: str) -> None:
    with pytest.raises(UnsafeArtwork) as excinfo:
        sniff_artwork(document)
    assert excinfo.value.reason == reason
    # A specific, catchable code — not the generic "unsupported format" a `None` would become.
    assert excinfo.value.code == "artwork.unsafe_svg"


def test_ordinary_print_artwork_is_accepted() -> None:
    """The line between this gate and clip art's, asserted as one document.

    Live ``<text>``, a gradient and an embedded raster are each rejected outright by
    ``core/svgclipart`` — correct for a mark a cutter must cut, and wrong for §9, where refusing
    them would refuse most real print files.
    """
    document = (
        b'<svg xmlns="http://www.w3.org/2000/svg" '
        b'xmlns:xlink="http://www.w3.org/1999/xlink" width="200" height="100">'
        b'<defs><linearGradient id="g"><stop offset="0" stop-color="#f00"/></linearGradient></defs>'
        b'<rect width="200" height="100" fill="url(#g)"/>'
        b'<text x="10" y="20" font-family="Cairo">\xd9\x86\xd8\xa8\xd8\xb1\xd8\xa7\xd8\xb3</text>'
        b'<image xlink:href="data:image/png;base64,iVBORw0KGgo=" width="10" height="10"/>'
        b'<use xlink:href="#g"/>'
        b"</svg>"
    )
    sniffed = sniff_artwork(document)
    assert sniffed is not None
    assert sniffed.format == "svg"


def test_an_svg_with_a_bom_and_an_xml_declaration_is_still_an_svg() -> None:
    document = b'\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8"?>' + SVG
    sniffed = sniff_artwork(document)
    assert sniffed is not None
    assert sniffed.format == "svg"


def test_non_svg_xml_is_an_unknown_format_not_an_unsafe_one() -> None:
    # "We don't take this" and "this tried to run script" must never collapse into one answer.
    assert sniff_artwork(b"<html><body><script>alert(1)</script></body></html>") is None


def test_a_dangerous_document_that_is_not_an_svg_is_not_reported_as_unsafe_svg() -> None:
    # The entity path decides identity without parsing; a non-SVG root must still fall through.
    document = b'<?xml version="1.0"?><!DOCTYPE note [<!ENTITY lol "ha">]><note><to/></note>'
    assert sniff_artwork(document) is None


# --- Half three: what this shop accepts (Rule 4) -----------------------------------------------


@pytest.mark.db
async def test_accepted_formats_falls_back_to_every_format_without_a_row(
    db_session: AsyncSession,
) -> None:
    assert await artwork_service.accepted_formats(db_session) == ALL_FORMATS


@pytest.mark.db
@pytest.mark.parametrize("value", ["", "not json", '"pdf"', "[]", '["nonsense"]'])
async def test_an_unparseable_or_empty_row_falls_back_rather_than_taking_uploads_offline(
    db_session: AsyncSession, value: str
) -> None:
    await db_session.merge(Setting(key=artwork_service.ACCEPTED_TYPES_SETTING, value=value))
    await db_session.flush()
    assert await artwork_service.accepted_formats(db_session) == ALL_FORMATS


@pytest.mark.db
async def test_the_row_narrows_the_list_and_unknown_names_are_ignored(
    db_session: AsyncSession,
) -> None:
    await db_session.merge(
        Setting(
            key=artwork_service.ACCEPTED_TYPES_SETTING,
            value='["PDF", "png", "psd"]',
        )
    )
    await db_session.flush()
    # Case-insensitive, ALL_FORMATS-ordered, and "psd" — which has no predicate — is dropped.
    assert await artwork_service.accepted_formats(db_session) == ("pdf", "png")


@pytest.mark.db
async def test_accept_artwork_refuses_a_format_the_row_omits(db_session: AsyncSession) -> None:
    await db_session.merge(Setting(key=artwork_service.ACCEPTED_TYPES_SETTING, value='["pdf"]'))
    await db_session.flush()

    accepted = await artwork_service.accept_artwork(db_session, PDF, filename="poster.pdf")
    assert accepted.format == "pdf"

    with pytest.raises(artwork_service.UnsupportedArtworkType) as excinfo:
        await artwork_service.accept_artwork(db_session, EPS, filename="poster.eps")
    assert excinfo.value.code == "artwork.unsupported_type"


@pytest.mark.db
async def test_accept_artwork_refuses_bytes_that_are_no_format_at_all(
    db_session: AsyncSession,
) -> None:
    with pytest.raises(artwork_service.UnsupportedArtworkType):
        await artwork_service.accept_artwork(db_session, ZIP, filename="artwork.pdf")


@pytest.mark.db
async def test_accept_artwork_propagates_the_unsafe_svg_refusal(db_session: AsyncSession) -> None:
    # Two refusals, two codes: the customer who exported a script-carrying SVG needs to be told
    # something different from the customer who brought a PSD.
    with pytest.raises(UnsafeArtwork):
        await artwork_service.accept_artwork(
            db_session,
            b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>',
            filename="artwork.svg",
        )


@pytest.mark.db
async def test_max_upload_bytes_prefers_the_row_over_the_config_default(
    db_session: AsyncSession,
) -> None:
    from app.core.config import settings

    assert await artwork_service.max_upload_bytes(db_session) == settings.upload_max_bytes
    assert settings.upload_max_bytes == 50 * 1024 * 1024  # §9's stated default

    await db_session.merge(
        Setting(key=artwork_service.MAX_UPLOAD_BYTES_SETTING, value=str(80 * 1024 * 1024))
    )
    await db_session.flush()
    assert await artwork_service.max_upload_bytes(db_session) == 80 * 1024 * 1024


@pytest.mark.db
@pytest.mark.parametrize("value", ["", "lots", "0", "-1"])
async def test_a_nonsense_cap_falls_back_to_the_config_default(
    db_session: AsyncSession, value: str
) -> None:
    from app.core.config import settings

    await db_session.merge(Setting(key=artwork_service.MAX_UPLOAD_BYTES_SETTING, value=value))
    await db_session.flush()
    assert await artwork_service.max_upload_bytes(db_session) == settings.upload_max_bytes


@pytest.mark.db
async def test_upload_meta_carries_ai_as_an_extension_of_pdf(db_session: AsyncSession) -> None:
    meta = await artwork_service.upload_meta(db_session)
    by_format = {accepted.format: accepted for accepted in meta.accepted_types}
    assert by_format["pdf"].extensions == ("pdf", "ai")
    assert by_format["pdf"].content_type == "application/pdf"
    assert set(by_format) == set(ALL_FORMATS)
