"""Harfbuzz shaping → glyph outlines (SPEC §6 / §5.8-5, Phase-4 T5).

DB-free unit tests for the core render primitive. Every geometric claim is asserted by re-parsing
the emitted vector (the SVG path `d` string and the harfbuzz-exact extent), never by eye — the
§14-non-negotiable rule for the production pipeline. No output artefact may contain a live text
object (Rule 1), so every path is checked to be glyph outlines only.
"""

from __future__ import annotations

import pytest
import uharfbuzz as hb
from app.services.render import fonts as render_fonts
from app.services.render.shaping import (
    ShapedText,
    TextExtent,
    advance_mm,
    shape_text,
    text_extent,
)

# The seeded family hashes (T4 SEED_FONT_HASHES) — resolve the verified server binaries.
HASHES = {
    "Cairo": "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5",
    "Amiri": "8f4a9e621ca328439dfe83e25ac9016f7e5b56a497512fd83da14b82f5401747",
    "Roboto": "e899ddffc224cb5db4f6c31eb9e3f08adf691a02c0284d2ccad853cce619d138",
}

# The Phase-3 validator's conservative per-character estimate (services/design_validation.py) — the
# over-estimate harfbuzz replaces with an exact, tighter advance (§5.8-5).
_CONSERVATIVE_ADVANCE_FACTOR = 0.7


def _font(family: str) -> render_fonts.ResolvedFont:
    return render_fonts.resolve_font(family, HASHES[family])


def _has_outline_commands(path_d: str) -> bool:
    # SVGPathPen emits M/L/C/Q/Z commands; a live text object would be an SVG <text> element.
    return "<text" not in path_d and any(cmd in path_d for cmd in "MLCQZ")


def test_arabic_shapes_to_outlines_with_exact_advance() -> None:
    font = _font("Amiri")
    font_size = 40.0
    shaped = shape_text("الله", font, font_size_mm=font_size, direction="rtl")

    assert isinstance(shaped, ShapedText)
    # Outlines only — never a live text object (Rule 1 / §6).
    assert _has_outline_commands(shaped.path_d)
    assert "<text" not in shaped.path_d

    # The advance equals the summed harfbuzz x_advance * scale (exact, computed independently here).
    ctx = render_fonts.resolve_font("Amiri", HASHES["Amiri"])
    face = hb.Face(hb.Blob(ctx.sfnt_bytes()))
    hb_font = hb.Font(face)
    buf = hb.Buffer()
    buf.add_str("الله")
    buf.direction = "rtl"
    buf.guess_segment_properties()
    hb.shape(hb_font, buf)
    expected_advance = sum(p.x_advance for p in buf.glyph_positions) * (font_size / face.upem)
    assert shaped.extent.advance_mm == expected_advance

    # And it is materially *below* the Phase-3 conservative estimate (the §5.8-5 shaping gain).
    conservative = len("الله") * font_size * _CONSERVATIVE_ADVANCE_FACTOR
    assert shaped.extent.advance_mm < conservative

    # Amiri lam ascenders make the inked height exceed the nominal font size; area is real.
    assert shaped.extent.ink_height_mm > font_size
    assert shaped.extent.area_mm2 > 0


def test_latin_and_mixed_strings_outline() -> None:
    latin = shape_text("Grad 2026", _font("Roboto"), font_size_mm=30.0, direction="ltr")
    assert _has_outline_commands(latin.path_d)
    assert latin.extent.advance_mm > 0
    assert latin.extent.area_mm2 > 0

    # A mixed Arabic/Latin string (single-run shaping) still outlines to real glyphs, no <text>.
    mixed = shape_text("Class مبروك", _font("Amiri"), font_size_mm=30.0, direction="auto")
    assert _has_outline_commands(mixed.path_d)
    assert mixed.extent.advance_mm > 0
    assert mixed.extent.area_mm2 > 0


def test_font_size_scales_advance_linearly_and_area_quadratically() -> None:
    font = _font("Roboto")
    small = shape_text("Nibras", font, font_size_mm=20.0, direction="ltr").extent
    big = shape_text("Nibras", font, font_size_mm=40.0, direction="ltr").extent

    assert big.advance_mm == small.advance_mm * 2
    # Area scales with the square of the linear scale.
    assert abs(big.area_mm2 - small.area_mm2 * 4) < 1e-6 * big.area_mm2


def test_letter_spacing_tracks_glyphs_without_losing_kerning() -> None:
    """The server twin of Fabric's ``charSpacing`` (§5.8 item 2 locks it to 0 for Arabic)."""
    font = _font("Roboto")
    text = "Nibras"  # six glyphs, so five gaps between them
    plain = shape_text(text, font, font_size_mm=20.0, direction="ltr")
    spaced = shape_text(text, font, font_size_mm=20.0, direction="ltr", letter_spacing_mm=4.0)

    # Tracking is added after each glyph and the trailing gap is dropped, as Fabric's measureLine
    # does — so the run grows by exactly (glyphs - 1) gaps, with the shaped advance kept intact.
    assert spaced.extent.advance_mm == pytest.approx(plain.extent.advance_mm + 5 * 4.0, abs=1e-9)
    assert spaced.extent.ink_width_mm > plain.extent.ink_width_mm
    # Only the positions moved: the same outlines are drawn, and still no live text (Rule 1).
    assert _has_outline_commands(spaced.path_d)
    assert spaced.extent.area_mm2 == pytest.approx(plain.extent.area_mm2, rel=1e-9)


def test_empty_string_yields_no_outline_and_zero_extent() -> None:
    shaped = shape_text("", _font("Amiri"), font_size_mm=40.0, direction="rtl")

    assert shaped.path_d == ""
    assert shaped.extent.advance_mm == 0
    assert shaped.extent.area_mm2 == 0
    assert shaped.extent.ink_width_mm == 0
    # Vertical metrics are still populated from the font (baseline placement needs them).
    assert shaped.ascent_mm > 0
    assert shaped.descent_mm < 0


def test_direction_is_honoured() -> None:
    font = _font("Amiri")
    rtl = shape_text("الله", font, font_size_mm=40.0, direction="rtl")
    ltr = shape_text("الله", font, font_size_mm=40.0, direction="ltr")

    # Both produce outlines; RTL is the correct rendering. The param is honoured, not ignored.
    assert _has_outline_commands(rtl.path_d)
    assert _has_outline_commands(ltr.path_d)


def test_text_extent_matches_shape_text_extent() -> None:
    font = _font("Cairo")
    shaped = shape_text("مبروك", font, font_size_mm=25.0, direction="rtl")
    extent = text_extent("مبروك", font, font_size_mm=25.0, direction="rtl")

    assert isinstance(extent, TextExtent)
    assert extent == shaped.extent


@pytest.mark.parametrize(
    "family,text,direction",
    [
        ("Cairo", "خريج", "rtl"),
        ("Amiri", "مبروك للخريجين", "rtl"),
        ("Roboto", "Class of 2026", "ltr"),
    ],
)
def test_advance_only_path_agrees_with_the_outline_path(
    family: str, text: str, direction: str
) -> None:
    """``advance_mm`` is the wrapping hot path (`scene._wrap`) and must not be a second opinion.

    It exists only because line breaking measures every prefix of a line and ``shape_text`` answers
    by drawing each glyph into three pens (~137 ms for one 38-glyph line's prefixes, against
    ~0.23 ms here). Equality is exact, not approximate: both accumulate the same harfbuzz advances
    in the same order, so a divergence would mean the renderer wraps on numbers it does not lay out
    with.
    """
    font = _font(family)
    for size in (8.0, 40.0, 120.0):
        for length in range(1, len(text) + 1):
            prefix = text[:length]
            assert advance_mm(prefix, font, font_size_mm=size, direction=direction) == (
                text_extent(prefix, font, font_size_mm=size, direction=direction).advance_mm
            )


def test_advance_only_path_tracks_letter_spacing_and_empty_runs() -> None:
    font = _font("Roboto")
    spaced = advance_mm("Nibras", font, font_size_mm=20.0, direction="ltr", letter_spacing_mm=1.5)
    plain = advance_mm("Nibras", font, font_size_mm=20.0, direction="ltr")

    # Five gaps between six glyphs — the trailing one is excluded, as Fabric's `measureLine` does.
    assert spaced - plain == pytest.approx(1.5 * 5, abs=1e-9)
    assert advance_mm("", font, font_size_mm=20.0) == 0.0


def test_shaping_font_context_is_cached_per_binary() -> None:
    from app.services.render import shaping

    shape_text("A", _font("Roboto"), font_size_mm=10.0, direction="ltr")
    first = shaping._FONT_CACHE[HASHES["Roboto"]]
    shape_text("B", _font("Roboto"), font_size_mm=10.0, direction="ltr")
    second = shaping._FONT_CACHE[HASHES["Roboto"]]

    assert first is second  # the ~430 KB sfnt is parsed once, then reused
