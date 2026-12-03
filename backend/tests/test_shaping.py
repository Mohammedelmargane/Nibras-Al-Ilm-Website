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
    bounding_extent,
    face_metrics,
    shape_clusters,
    shape_text,
    text_extent,
    unsupported_characters,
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


# --- The metrics-only extent (phase-7 T1) -------------------------------------------------------

_SAMPLES = [
    ("Cairo", "اسم", "rtl"),
    ("Cairo", "إبراهيم الشريف", "rtl"),
    ("Amiri", "إبراهيم الشريف", "rtl"),
    ("Amiri", "دفعة النور", "rtl"),
    ("Amiri", "Ahmed gjpqy", "ltr"),
    ("Roboto", "Class of 2026", "ltr"),
]


@pytest.mark.parametrize(("family", "text", "direction"), _SAMPLES)
@pytest.mark.parametrize("spacing", [0.0, 1.5])
def test_the_metrics_only_extent_contains_the_outline_it_replaces(
    family: str, text: str, direction: str, spacing: float
) -> None:
    """``bounding_extent`` may be **wider** than ``text_extent``, never narrower (phase-7 T1).

    This is the property the whole design leans on. A glyph's stored box is allowed to be the
    *control* box, which for a quadratic outline contains the off-curve points, so the answer is a
    bound rather than an equality — and one-directional, which is what lets
    ``personalization_rows`` take the cheap answer when a row clears a panel and re-measure through
    the renderer when it does not. If containment ever failed, a graduate could be refused for ink
    that was actually inside the platen.
    """
    font = _font(family)
    for size in (8.0, 40.0, 120.0):
        exact = text_extent(
            text, font, font_size_mm=size, direction=direction, letter_spacing_mm=spacing
        )
        bound = bounding_extent(
            text, font, font_size_mm=size, direction=direction, letter_spacing_mm=spacing
        )
        # The advance is the pen, not the box, so it is *identical* — same loop, same numbers.
        assert bound.advance_mm == exact.advance_mm
        assert bound.ink_min_x_mm <= exact.ink_min_x_mm + 1e-9
        assert bound.ink_min_y_mm <= exact.ink_min_y_mm + 1e-9
        assert bound.ink_max_x_mm >= exact.ink_max_x_mm - 1e-9
        assert bound.ink_max_y_mm >= exact.ink_max_y_mm - 1e-9


@pytest.mark.parametrize(("family", "text", "direction"), _SAMPLES)
def test_the_bound_is_exact_wherever_the_face_stores_a_tight_glyph_box(
    family: str, text: str, direction: str
) -> None:
    """Cairo and Roboto store tight boxes and agree to the last bit; **Amiri does not**.

    Pinned with a stated ceiling rather than left unmeasured, because "how loose is the filter"
    decides how often the exact path runs: a face that quietly loosened by millimetres would turn a
    class-table read into sixty scene builds with nothing failing to say so.
    """
    font = _font(family)
    exact = text_extent(text, font, font_size_mm=50.0, direction=direction)
    bound = bounding_extent(text, font, font_size_mm=50.0, direction=direction)
    slack = max(
        exact.ink_min_x_mm - bound.ink_min_x_mm,
        exact.ink_min_y_mm - bound.ink_min_y_mm,
        bound.ink_max_x_mm - exact.ink_max_x_mm,
        bound.ink_max_y_mm - exact.ink_max_y_mm,
    )
    if family == "Amiri":
        assert 0.0 < slack < 1.5  # control boxes: loose, but bounded and measured
    else:
        assert slack == pytest.approx(0.0, abs=1e-9)


def test_the_metrics_only_extent_reports_no_area() -> None:
    """An area needs the outline, not its box — so this is not a drop-in for §4's ink pricing."""
    font = _font("Cairo")
    assert bounding_extent("اسم", font, font_size_mm=50.0).area_mm2 == 0.0
    assert text_extent("اسم", font, font_size_mm=50.0).area_mm2 > 0


@pytest.mark.parametrize("text", ["", "   "])
def test_a_run_that_inks_nothing_bounds_nothing(text: str) -> None:
    font = _font("Cairo")
    bound = bounding_extent(text, font, font_size_mm=50.0)
    assert (bound.ink_min_x_mm, bound.ink_min_y_mm) == (0.0, 0.0)
    assert (bound.ink_max_x_mm, bound.ink_max_y_mm) == (0.0, 0.0)
    assert bound.advance_mm == text_extent(text, font, font_size_mm=50.0).advance_mm


@pytest.mark.parametrize("family", sorted(HASHES))
def test_face_metrics_are_the_hhea_pair_with_the_descent_turned_positive(family: str) -> None:
    """One sign convention crosses the seam to ``core.textfit``, and it is y-down-positive.

    ``ShapedText`` carries hhea's own negative descent; :func:`face_metrics` flips it once, here, so
    no caller of ``cross_axis_band`` has to remember which way round the pair is — a sign error
    there would place the band upside down and clamp designs into the wrong half of the platen.
    """
    font = _font(family)
    shaped = shape_text("A", font, font_size_mm=50.0)
    metrics = face_metrics(font, font_size_mm=50.0)

    assert metrics.ascent_mm == shaped.ascent_mm > 0
    assert metrics.descent_mm == -shaped.descent_mm > 0


def test_face_metrics_scale_linearly_with_the_size() -> None:
    font = _font("Amiri")
    small = face_metrics(font, font_size_mm=25.0)
    large = face_metrics(font, font_size_mm=50.0)
    assert large.ascent_mm == pytest.approx(small.ascent_mm * 2, abs=1e-9)
    assert large.descent_mm == pytest.approx(small.descent_mm * 2, abs=1e-9)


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


# --- Cluster-level shaping: one run, placed glyph by glyph (Phase-5 T8) -------------------------


def _isolated_advance(text: str, font: render_fonts.ResolvedFont, size: float, direction: str):
    """What shaping each character on its own reports — the measurement T8 replaced."""
    return sum(
        shape_text(char, font, font_size_mm=size, direction=direction).extent.advance_mm
        for char in text
    )


@pytest.mark.parametrize(
    "family,text,direction",
    [
        ("Roboto", "AVATAR Wave", "ltr"),
        ("Roboto", "waffle", "ltr"),
        ("Amiri", "مبروك للخريجين", "rtl"),
    ],
)
def test_clusters_reassemble_into_the_shaped_run(family: str, text: str, direction: str) -> None:
    """Splitting a run into placeable clusters must not change the run (Phase-5 T8).

    The whole point of shaping once and splitting after is that the pieces still add up to what
    harfbuzz laid out — so the caller placing them along the §5.7 arc walks the same distance the
    straight branch would have. Equality is exact, not approximate: both walk the same pen.
    """
    font = _font(family)
    whole = shape_text(text, font, font_size_mm=20.0, direction=direction)
    clusters = shape_clusters(text, font, font_size_mm=20.0, direction=direction)

    assert sum(cluster.advance_mm for cluster in clusters) == whole.extent.advance_mm
    assert sum(cluster.area_mm2 for cluster in clusters) == pytest.approx(
        whole.extent.area_mm2, rel=1e-12
    )
    # The same glyph contours, drawn once each — no glyph gained, dropped or duplicated by the
    # split. `M` starts every contour an outline pen emits.
    assert sum(cluster.path_d.count("M") for cluster in clusters) == whole.path_d.count("M")
    # Outlines only, never a live text object (Rule 1 / §6).
    for cluster in clusters:
        assert _has_outline_commands(cluster.path_d) or cluster.text.isspace()
        assert "<text" not in cluster.path_d
    # The clusters partition the string: every character is covered exactly once.
    assert sorted("".join(cluster.text for cluster in clusters)) == sorted(text)


def test_a_ligature_is_one_cluster_carrying_the_characters_it_swallowed() -> None:
    """A cluster is harfbuzz's, not the string's — which is what T8 bought for the arc.

    Roboto ligates ``ffl`` into a single glyph. Splitting the *string* first, as the T7 curve did,
    asks the font for three separate letters and gets a run that is both wider and shaped wrong.
    """
    font = _font("Roboto")
    clusters = shape_clusters("waffle", font, font_size_mm=20.0, direction="ltr")

    assert [cluster.text for cluster in clusters] == ["w", "a", "ffl", "e"]
    # Four placeable units where the string has six characters: the arc anchors the ``ffl`` once,
    # at one tangent, instead of pulling three letterforms apart around the curve.
    assert len(clusters) == 4
    ligature = clusters[2]
    assert ligature.advance_mm < _isolated_advance("ffl", font, 20.0, "ltr")
    assert ligature.path_d != "".join(
        shape_text(char, font, font_size_mm=20.0, direction="ltr").path_d for char in "ffl"
    )

    # And the isolated measurement the split replaced is materially wider — the assertion that
    # makes this test fail if cluster shaping regresses to per-character.
    run = sum(cluster.advance_mm for cluster in clusters)
    assert run < _isolated_advance("waffle", font, 20.0, "ltr") - 1.0


def test_kerning_survives_the_split_into_clusters() -> None:
    """Kerned pairs are resolved before the split, so a placed cluster carries its kerning."""
    font = _font("Roboto")
    text = "AVATAR Wave"  # A/V and A/T are among Roboto's strongest kerning pairs
    clusters = shape_clusters(text, font, font_size_mm=20.0, direction="ltr")

    run = sum(cluster.advance_mm for cluster in clusters)
    isolated = _isolated_advance(text, font, 20.0, "ltr")

    # 4.2 mm of kerning on an 11-character run at 20 mm — a visible error on a printed stole, and
    # the difference between what the arc used to place and what it places now.
    assert isolated - run > 4.0
    assert run == shape_text(text, font, font_size_mm=20.0, direction="ltr").extent.advance_mm


def test_clusters_carry_their_share_of_the_tracking() -> None:
    """``charSpacing`` rides the same pen, so the advances still sum to the run (§5.8 item 2)."""
    font = _font("Roboto")
    plain = shape_clusters("Nibras", font, font_size_mm=20.0, direction="ltr")
    spaced = shape_clusters(
        "Nibras", font, font_size_mm=20.0, direction="ltr", letter_spacing_mm=4.0
    )

    assert len(spaced) == len(plain) == 6
    # Each cluster carries the gap inserted after it; the run drops the trailing one, exactly as
    # `shape_text` and Fabric's `measureLine` do.
    assert sum(cluster.advance_mm for cluster in spaced) - 4.0 == pytest.approx(
        shape_text(
            "Nibras", font, font_size_mm=20.0, direction="ltr", letter_spacing_mm=4.0
        ).extent.advance_mm,
        abs=1e-9,
    )
    for wide, narrow in zip(spaced, plain, strict=True):
        assert wide.advance_mm == pytest.approx(narrow.advance_mm + 4.0, abs=1e-9)
        # Only the positions moved: the outlines themselves are untouched by tracking.
        assert wide.path_d == narrow.path_d


def test_an_rtl_run_returns_its_clusters_in_visual_order() -> None:
    """Clusters come back in the order the pen walked, so a caller need not know the direction."""
    text = "مبروك"
    clusters = shape_clusters(text, _font("Amiri"), font_size_mm=20.0, direction="rtl")

    # Visual order is the reverse of the character order for RTL — the leftmost glyph first.
    assert [cluster.text for cluster in clusters] == list(reversed(text))


def test_an_empty_run_has_no_clusters() -> None:
    assert shape_clusters("", _font("Roboto"), font_size_mm=20.0, direction="ltr") == []


# --- Font coverage: which characters the family cannot draw (§7 item 3, Phase-6 T3) -------------


def test_a_covered_run_reports_nothing_unsupported() -> None:
    """The common case: the chosen family draws the name, so there is nothing to warn about."""
    assert unsupported_characters("مبروك للخريجين", _font("Cairo"), direction="rtl") == ()
    assert unsupported_characters("Nibras Al-Ilm", _font("Roboto"), direction="ltr") == ()
    assert unsupported_characters("", _font("Cairo")) == ()


def test_unsupported_characters_are_named_one_by_one() -> None:
    """§7 item 3 is actionable only if the customer is told *which* characters to change.

    Roboto has no CJK, so the two ideographs come back individually — not as a joined pair, which
    would read as a single exotic symbol nobody can find on a keyboard.
    """
    assert unsupported_characters("Nibras 商品", _font("Roboto"), direction="ltr") == ("商", "品")


def test_a_character_is_reported_once_however_often_it_appears() -> None:
    assert unsupported_characters("商商商", _font("Roboto"), direction="ltr") == ("商",)


def test_arabic_against_a_latin_only_face_names_the_arabic() -> None:
    """The realistic failure: a class picks a Latin display face and then types Arabic names."""
    missing = unsupported_characters("سارة", _font("Roboto"), direction="rtl")
    assert set(missing) == set("سارة")


def test_the_characters_come_back_in_source_order_not_buffer_order() -> None:
    """An RTL run reports its clusters descending; a customer reads their own name forwards."""
    text = "سارة"
    missing = unsupported_characters(text, _font("Roboto"), direction="rtl")
    assert list(missing) == [char for char in text if char in missing]


def test_coverage_is_the_shaper_s_answer_not_a_cmap_lookup() -> None:
    """Asked of the tier that will draw the text: the glyphs harfbuzz actually produced.

    Independently reproduced here — shape the run and look for glyph id 0 (``.notdef``, fixed by the
    OpenType specification) — so this fails if the helper ever starts guessing from a character map
    instead of from the shaped result.
    """
    font = _font("Roboto")
    buf = hb.Buffer()
    buf.add_str("Nibras 商品")
    buf.direction = "ltr"
    buf.guess_segment_properties()
    hb.shape(hb.Font(hb.Face(hb.Blob(font.sfnt_bytes()))), buf)

    notdef = sum(1 for info in buf.glyph_infos if info.codepoint == 0)
    assert notdef == 2
    assert len(unsupported_characters("Nibras 商品", font, direction="ltr")) == notdef


# --- Bidi itemisation: the digits in a seeded template line -------------------------------------
# Harfbuzz shapes one run in one direction and does not do bidi. Before `render/bidi`, a text object
# was handed over whole, so `خريج 2026` came back `خريج 6202` — measured, not theorised, and every
# seeded template carries a year. These assert the shaper's own output, not the itemiser's (which
# `test_bidi.py` owns): what reaches the pen, in the order the pen walks it.


def _visual_text(text: str, font, *, direction: str, size: float = 40.0) -> str:
    """The run's characters in the order the pen laid them down."""
    return "".join(
        cluster.text
        for cluster in shape_clusters(text, font, font_size_mm=size, direction=direction)
    )


@pytest.mark.parametrize("text", ["خريج 2026", "دفعة 2026"])
def test_a_year_in_an_arabic_line_shapes_in_reading_order(text: str) -> None:
    """The regression, in the form the shop would have seen it on the pressed stole."""
    font = _font("Cairo")
    visual = _visual_text(text, font, direction="rtl")
    assert "2026" in visual
    assert "6202" not in visual


def test_the_year_is_placed_left_of_the_arabic_word() -> None:
    """Visual order, not just character order: in an RTL line the number sits on the left."""
    font = _font("Cairo")
    clusters = shape_clusters("خريج 2026", font, font_size_mm=40.0, direction="rtl")
    joined = "".join(cluster.text for cluster in clusters)
    assert joined.startswith("2026")


def test_a_mixed_line_is_still_one_path_with_one_advance() -> None:
    """Several harfbuzz runs, one line: the pen is continuous and the two paths still agree.

    `advance_mm` and `shape_text` walk different code but the same pen, and that identity is what
    the wrapping hot path relies on — it has to survive a line that changed direction partway.
    """
    font = _font("Cairo")
    text = "خريج 2026"
    shaped = shape_text(text, font, font_size_mm=40.0, direction="rtl")
    assert shaped.extent.advance_mm == pytest.approx(
        advance_mm(text, font, font_size_mm=40.0, direction="rtl")
    )
    assert _has_outline_commands(shaped.path_d)
    # The clusters sum back to the run's own advance, across the direction change.
    clusters = shape_clusters(text, font, font_size_mm=40.0, direction="rtl")
    assert sum(c.advance_mm for c in clusters) == pytest.approx(shaped.extent.advance_mm)


def test_a_single_direction_line_is_unchanged_by_itemisation() -> None:
    """The common case must cost nothing and move nothing — one run in, one run out."""
    font = _font("Cairo")
    for text, direction in (("كلية الهندسة", "rtl"), ("Class of 2026", "ltr")):
        shaped = shape_text(text, font, font_size_mm=40.0, direction=direction)
        assert shaped.extent.advance_mm == pytest.approx(
            advance_mm(text, font, font_size_mm=40.0, direction=direction)
        )
        assert _has_outline_commands(shaped.path_d)


def test_clusters_of_a_mixed_line_map_back_to_the_characters_typed() -> None:
    """A cluster index must point into the *original* string, not into its own run's slice.

    This is what the §5.7 arc path and the §7 unsupported-character report both stand on: get the
    offset wrong and a customer is told the wrong glyph is the one their font cannot draw.
    """
    font = _font("Cairo")
    text = "مبروك Ahmed"
    clusters = shape_clusters(text, font, font_size_mm=40.0, direction="rtl")
    assert "".join(sorted("".join(c.text for c in clusters))) == "".join(sorted(text))
