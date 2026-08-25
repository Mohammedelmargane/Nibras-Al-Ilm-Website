"""``canvas_json`` → SVG scene reconstruction (SPEC §6 / §5.4 / §5.5, Phase-4 T6).

DB-free unit tests for the shared scene every output family consumes. Every geometric claim is
asserted by **re-parsing the emitted vector** — the path ``d`` string through a ``BoundsPen``, the
SVG through an XML parser — never by eye (the §14-non-negotiable rule for the production pipeline).
No output artefact may contain a live text object (Rule 1), and no extent may come from a
client-supplied width (Rule 3 / §5.8 item 5); both are asserted directly.
"""

from __future__ import annotations

from xml.etree import ElementTree

import pytest
from app.core.fabric import CLIP_ART_TYPES, SUPPORTED_OBJECT_TYPES
from app.services.render import fonts as render_fonts
from app.services.render.scene import (
    FABRIC_FONT_SIZE_MULT,
    Scene,
    SceneError,
    build_scene,
)
from app.services.render.shaping import text_extent
from fontTools.misc.transform import Transform
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path

# The seeded family hashes (T4 SEED_FONT_HASHES) — resolve the verified server binaries.
HASHES = {
    "Cairo": "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5",
    "Amiri": "8f4a9e621ca328439dfe83e25ac9016f7e5b56a497512fd83da14b82f5401747",
    "Roboto": "e899ddffc224cb5db4f6c31eb9e3f08adf691a02c0284d2ccad853cce619d138",
}

SVG_NS = "{http://www.w3.org/2000/svg}"

# A stole print area (the seeded 250 × 1600 mm platen), §5.4.
WIDTH_MM = 250.0
HEIGHT_MM = 1600.0

GOLD = "#d4af37"
WHITE = "#ffffff"

# A clip-art row's geometry, as `core.svgclipart` normalises it: millimetres, bounding box top-left
# at the origin, closed. A 40 mm square makes every placement assertion exact.
MARK_ID = 7
MARK_SIDE_MM = 40.0
MARK_PATH = "M0 0H40V40H0Z"


@pytest.fixture(scope="module")
def fonts() -> dict[str, render_fonts.ResolvedFont]:
    return {family: render_fonts.resolve_font(family, sha) for family, sha in HASHES.items()}


def _text_object(**overrides: object) -> dict:
    """A serialized Fabric v6 Textbox, as `StoleCanvas` freezes one into `canvas_json`."""
    obj: dict = {
        "type": "Textbox",
        "text": "Nibras",
        "fontFamily": "Roboto",
        "fontSize": 20,
        "fill": WHITE,
        "left": 0,
        "top": 0,
        "width": 200,
        "direction": "ltr",
        "textAlign": "left",
        "splitByGrapheme": True,
    }
    obj.update(overrides)
    return obj


def _scene(fonts: dict, *objects: dict) -> Scene:
    return build_scene(
        {"objects": list(objects)},
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts=fonts,
        clip_art={MARK_ID: MARK_PATH},
    )


def _mark_object(**overrides: object) -> dict:
    """A placed clip-art mark: a reference plus placement, never geometry (phase-5 Q3)."""
    obj: dict = {
        "type": "Path",
        "clipArtId": MARK_ID,
        "fill": GOLD,
        "left": 0,
        "top": 0,
        "scaleX": 1,
        "scaleY": 1,
        "angle": 0,
    }
    obj.update(overrides)
    return obj


def _bbox(path_d: str) -> tuple[float, float, float, float]:
    """Re-parse an emitted path and return its (min_x, min_y, max_x, max_y) in mm."""
    pen = BoundsPen(None)
    parse_path(path_d, pen)
    assert pen.bounds is not None, "path inked nothing"
    return pen.bounds


def test_two_objects_render_as_outlined_paths_at_true_mm(fonts: dict) -> None:
    scene = _scene(
        fonts,
        _text_object(text="Class", left=20, top=100),
        _text_object(text="مبروك", fontFamily="Amiri", direction="rtl", left=40, top=500),
    )
    svg = scene.to_svg()
    root = ElementTree.fromstring(svg)

    # Rule 1 / §6: outlines only — not one live text object anywhere in the artefact.
    assert root.findall(f".//{SVG_NS}text") == []
    assert root.findall(f".//{SVG_NS}tspan") == []
    assert "<text" not in svg

    paths = root.findall(f"{SVG_NS}path")
    assert len(paths) == 2

    # True physical size with a 1:1 millimetre user space (§5.4).
    assert root.get("width") == "250mm"
    assert root.get("height") == "1600mm"
    assert root.get("viewBox") == "0 0 250 1600"

    # Each object lands at its own mm position: ink starts just right of `left`, and the baseline
    # sits `fontSize * 1.13` below `top` (Fabric's geometry), so ink straddles it.
    first, second = (_bbox(str(path.get("d"))) for path in paths)
    assert 20 <= first[0] < 20 + 5
    assert first[1] < 100 + 20 * FABRIC_FONT_SIZE_MULT < first[3]
    assert 40 <= second[0] < 40 + 5
    assert second[1] < 500 + 20 * FABRIC_FONT_SIZE_MULT < second[3]


def test_alignment_matches_fabric_within_the_box(fonts: dict) -> None:
    box = 200.0
    advance = text_extent("Nibras", fonts["Roboto"], font_size_mm=20.0, direction="ltr").advance_mm

    left = _scene(fonts, _text_object(textAlign="left", width=box)).paths[0]
    right = _scene(fonts, _text_object(textAlign="right", width=box)).paths[0]
    center = _scene(fonts, _text_object(textAlign="center", width=box)).paths[0]

    diff = box - advance
    assert _bbox(right.path_d)[0] - _bbox(left.path_d)[0] == pytest.approx(diff, abs=1e-6)
    assert _bbox(center.path_d)[0] - _bbox(left.path_d)[0] == pytest.approx(diff / 2, abs=1e-6)
    # A right-aligned run ends at the box's right edge (its ink stops just inside it).
    assert _bbox(right.path_d)[2] <= box
    assert _bbox(right.path_d)[2] > box - 2


def test_hard_line_breaks_stack_by_fabric_line_height(fonts: dict) -> None:
    font_size, line_height = 20.0, 1.16
    scene = _scene(
        fonts, _text_object(text="Nibras\nNibras", fontSize=font_size, lineHeight=line_height)
    )

    assert len(scene.paths) == 2
    first, second = (_bbox(path.path_d) for path in scene.paths)
    expected = font_size * FABRIC_FONT_SIZE_MULT * line_height
    # Identical text on both lines, so the whole bbox is displaced by exactly one line advance.
    assert second[1] - first[1] == pytest.approx(expected, abs=1e-6)
    assert second[0] == pytest.approx(first[0], abs=1e-9)


def test_long_text_wraps_at_the_box_width(fonts: dict) -> None:
    box = 60.0
    scene = _scene(
        fonts,
        _text_object(
            text="Congratulations to the graduating class of two thousand twenty six",
            fontSize=8,
            width=box,
            splitByGrapheme=False,
        ),
    )

    assert len(scene.paths) >= 3  # the editor wrapped it; so does the server
    for path in scene.paths:
        min_x, _, max_x, _ = _bbox(path.path_d)
        assert max_x - min_x <= box
    # Wrapping splits the source text, it never invents or drops words.
    assert " ".join(path.text for path in scene.paths).split() == (
        "Congratulations to the graduating class of two thousand twenty six".split()
    )


def test_rotation_turns_the_geometry_about_the_objects_origin(fonts: dict) -> None:
    flat = _bbox(_scene(fonts, _text_object(left=0, top=0)).paths[0].path_d)
    turned = _bbox(_scene(fonts, _text_object(left=0, top=0, angle=90)).paths[0].path_d)

    # A 90° clockwise turn about (left, top) maps (x, y) → (-y, x).
    assert turned[0] == pytest.approx(-flat[3], abs=1e-6)
    assert turned[1] == pytest.approx(flat[0], abs=1e-6)
    assert turned[2] == pytest.approx(-flat[1], abs=1e-6)
    assert turned[3] == pytest.approx(flat[2], abs=1e-6)


def test_scale_scales_the_outlines_and_the_area(fonts: dict) -> None:
    plain = _scene(fonts, _text_object(left=0, top=0)).paths[0]
    scaled = _scene(fonts, _text_object(left=0, top=0, scaleX=2, scaleY=3)).paths[0]

    flat, big = _bbox(plain.path_d), _bbox(scaled.path_d)
    assert big[2] - big[0] == pytest.approx((flat[2] - flat[0]) * 2, abs=1e-6)
    assert big[3] - big[1] == pytest.approx((flat[3] - flat[1]) * 3, abs=1e-6)
    # The exact filled area scales with both axes (the hook the Q4 printed-area price will read).
    assert scaled.area_mm2 == pytest.approx(plain.area_mm2 * 6, rel=1e-9)


def test_colors_are_ordered_and_separable_for_vinyl(fonts: dict) -> None:
    scene = _scene(
        fonts,
        _text_object(text="one", fill=GOLD, top=0),
        _text_object(text="two", fill=WHITE, top=100),
        _text_object(text="three", fill=GOLD.upper(), top=200),
    )

    # First-seen (stacking) order, case-folded — the §6 per-colour separation order.
    assert scene.colors() == (GOLD, WHITE)

    gold = scene.subset_by_color(GOLD)
    assert [path.text for path in gold.paths] == ["one", "three"]
    assert gold.colors() == (GOLD,)
    # A cut file is still at true size, and still carries no live text.
    assert gold.width_mm == WIDTH_MM and gold.height_mm == HEIGHT_MM
    assert "<text" not in gold.to_svg()


def test_arabic_extent_comes_from_harfbuzz_not_the_client_width(fonts: dict) -> None:
    """Rule 3 / §5.8-5: the client's `width` is a box, never the run's measured extent."""
    lying_width = 240.0
    scene = _scene(
        fonts,
        _text_object(
            text="مبروك",
            fontFamily="Amiri",
            fontSize=30,
            direction="rtl",
            textAlign="left",
            width=lying_width,
            left=0,
            top=0,
        ),
    )

    min_x, _, max_x, _ = _bbox(scene.paths[0].path_d)
    exact = text_extent("مبروك", fonts["Amiri"], font_size_mm=30.0, direction="rtl")
    assert max_x - min_x == pytest.approx(exact.ink_width_mm, abs=1e-9)
    assert max_x - min_x < lying_width / 2  # nowhere near the declared box


def test_declared_direction_is_ignored_when_it_contradicts_the_script(fonts: dict) -> None:
    """Latin inside an RTL-declared box must not come out reversed (the browser applies bidi)."""
    as_ltr = _scene(fonts, _text_object(text="2026", direction="ltr")).paths[0]
    as_rtl = _scene(fonts, _text_object(text="2026", direction="rtl")).paths[0]

    assert as_rtl.path_d == as_ltr.path_d


def test_letter_spacing_widens_a_latin_run(fonts: dict) -> None:
    """§5.8-2 locks charSpacing to 0 for Arabic; a Latin design may set it, so it is honoured."""
    plain = _scene(fonts, _text_object(text="Nibras", charSpacing=0)).paths[0]
    spaced = _scene(fonts, _text_object(text="Nibras", charSpacing=200)).paths[0]

    flat, wide = _bbox(plain.path_d), _bbox(spaced.path_d)
    # charSpacing is 1/1000 em, applied after each glyph: "Nibras" gains 5 gaps of 0.2 × 20 mm.
    assert wide[2] - wide[0] == pytest.approx((flat[2] - flat[0]) + 5 * 0.2 * 20, abs=1e-6)


def test_the_type_gate_reads_the_shared_capability_registry(fonts: dict) -> None:
    """The renderer does not keep its own opinion of what it can build (Phase-5 T1).

    Both tiers gate on ``app.core.fabric.SUPPORTED_OBJECT_TYPES``; the cross-tier invariant itself
    lives in ``tests/test_capability_parity.py``. Here we only assert this module honours it — that
    a supported tag reaches the builder and an unsupported one is refused by the registry, with the
    error naming the registry so the next person knows where to add a type.
    """
    for tag in SUPPORTED_OBJECT_TYPES - CLIP_ART_TYPES:
        assert _scene(fonts, _text_object(type=tag)).paths, f"{tag} should have reached the builder"
    for tag in CLIP_ART_TYPES:
        assert _scene(fonts, _mark_object(type=tag)).paths, f"{tag} should have reached the builder"

    with pytest.raises(SceneError, match="capability registry"):
        _scene(fonts, _text_object(type="polygon"))


def test_unreconstructable_designs_raise_loudly(fonts: dict) -> None:
    with pytest.raises(SceneError, match="no verified server font"):
        _scene(fonts, _text_object(fontFamily="Comic Sans"))
    with pytest.raises(SceneError, match="unsupported type"):
        _scene(fonts, {"type": "Image", "left": 0, "top": 0, "src": "x.png"})
    with pytest.raises(SceneError, match="unsupported type"):
        _scene(fonts, {"left": 0, "top": 0})  # no `type` at all
    with pytest.raises(SceneError, match="not a hex colour"):
        _scene(fonts, _text_object(fill="rgb(0,0,0)"))
    with pytest.raises(SceneError, match="flipX"):
        _scene(fonts, _text_object(flipX=True))
    with pytest.raises(SceneError, match="fontFamily"):
        _scene(fonts, _text_object(fontFamily=""))


def test_empty_and_invisible_content_yields_an_empty_scene(fonts: dict) -> None:
    empty = _scene(fonts)
    assert empty.paths == ()
    assert empty.colors() == ()
    root = ElementTree.fromstring(empty.to_svg())
    assert root.findall(f"{SVG_NS}path") == []
    assert root.get("width") == "250mm"

    # A hidden object is not printed, and a whitespace-only line inks nothing.
    assert _scene(fonts, _text_object(visible=False)).paths == ()
    assert _scene(fonts, _text_object(text="   ")).paths == ()
    # …and an unsupported object that is hidden never even reaches the type check.
    assert _scene(fonts, {"type": "Image", "visible": False}).paths == ()


def test_transformed_bakes_the_transform_and_can_resize_the_page(fonts: dict) -> None:
    """The hook the sublimation output mirrors through (T7); coordinates, not group transforms."""
    scene = _scene(fonts, _text_object(text="Nibras", left=10, top=20))
    flat = _bbox(scene.paths[0].path_d)

    bleed = 3.0
    mirrored = scene.transformed(
        Transform().translate(bleed + WIDTH_MM, bleed).scale(-1.0, 1.0),
        width_mm=WIDTH_MM + 2 * bleed,
        height_mm=HEIGHT_MM + 2 * bleed,
    )
    turned = _bbox(mirrored.paths[0].path_d)

    # x → bleed + (width - x), y → bleed + y.
    assert turned[0] == pytest.approx(bleed + WIDTH_MM - flat[2], abs=1e-6)
    assert turned[2] == pytest.approx(bleed + WIDTH_MM - flat[0], abs=1e-6)
    assert turned[1] == pytest.approx(bleed + flat[1], abs=1e-6)
    assert mirrored.width_mm == WIDTH_MM + 2 * bleed
    assert mirrored.height_mm == HEIGHT_MM + 2 * bleed
    # Everything but the geometry rides along unchanged.
    assert mirrored.paths[0].fill == scene.paths[0].fill
    assert mirrored.paths[0].text == scene.paths[0].text
    assert mirrored.paths[0].object_index == scene.paths[0].object_index
    # The page size is optional — omitting it keeps the current one.
    assert scene.transformed(Transform()).width_mm == WIDTH_MM


def test_recolored_maps_every_fill(fonts: dict) -> None:
    """The hook the §6 sublimation colour correction applies through (T7)."""
    scene = _scene(
        fonts,
        _text_object(text="one", fill=GOLD),
        _text_object(text="two", fill=WHITE, top=100),
    )
    corrected = scene.recolored(lambda fill: "#B8930F" if fill == GOLD else fill)

    assert corrected.colors() == ("#b8930f", WHITE)  # mapped, and normalised to lowercase
    # Geometry is untouched — only the colour changed.
    assert [path.path_d for path in corrected.paths] == [path.path_d for path in scene.paths]


# --- Clip art (Phase-5 T4) ---------------------------------------------------


def test_a_mark_lands_at_its_placed_position_and_size(fonts: dict) -> None:
    """§6/§5.4: the row's geometry, placed at true millimetres.

    The mark is normalised with its bounding box's top-left at the origin (T3), so ``left``/``top``
    place it directly — the same transform a text object gets, with no baseline offset.
    """
    scene = _scene(fonts, _mark_object(left=30, top=120))
    (mark,) = scene.paths

    min_x, min_y, max_x, max_y = _bbox(mark.path_d)
    assert (min_x, min_y) == pytest.approx((30.0, 120.0), abs=0.001)
    # The T4 acceptance tolerance is 0.05 mm; the emitted path is three orders of magnitude tighter.
    assert (max_x - min_x, max_y - min_y) == pytest.approx((MARK_SIDE_MM, MARK_SIDE_MM), abs=0.001)
    assert mark.fill == GOLD
    assert mark.text == ""  # a mark has no text, so it stays out of the job sheet's line list


def test_a_marks_geometry_comes_from_the_row_never_from_the_object(fonts: dict) -> None:
    """Rule 3 in its strongest form: the customer cannot put geometry into a print file.

    A Fabric ``Path`` serializes its own ``path`` array. The renderer resolves ``clipArtId`` and
    ignores that array completely, so an object whose declared geometry contradicts the library
    renders **the library's** mark: the artwork cannot drift, and nothing arbitrary gets injected.
    """
    honest = _scene(fonts, _mark_object()).paths[0]
    forged = _scene(
        fonts,
        _mark_object(path="M0 0 L900 900 Z", width=900, height=900),
    ).paths[0]

    assert forged.path_d == honest.path_d
    assert _bbox(forged.path_d)[2] == pytest.approx(MARK_SIDE_MM, abs=0.001)


def test_scaling_a_mark_scales_its_geometry_and_its_area(fonts: dict) -> None:
    full = _scene(fonts, _mark_object()).paths[0]
    half = _scene(fonts, _mark_object(scaleX=0.5, scaleY=0.5)).paths[0]

    assert _bbox(half.path_d)[2] == pytest.approx(MARK_SIDE_MM / 2, abs=0.001)
    # Area feeds §4's printed_area_cost: half the linear size is a quarter of the ink.
    assert full.area_mm2 == pytest.approx(MARK_SIDE_MM**2, abs=0.001)
    assert half.area_mm2 == pytest.approx(MARK_SIDE_MM**2 / 4, abs=0.001)


def test_rotating_a_mark_turns_it_about_its_origin(fonts: dict) -> None:
    """The same rotation-about-top-left the text branch and the validator's bounds check assume."""
    turned = _scene(fonts, _mark_object(left=100, top=100, angle=90)).paths[0]

    min_x, min_y, max_x, max_y = _bbox(turned.path_d)
    # A square turned 90° about (100, 100) sweeps into negative x and keeps its size.
    assert (max_x, min_y) == pytest.approx((100.0, 100.0), abs=0.001)
    assert (max_x - min_x, max_y - min_y) == pytest.approx((MARK_SIDE_MM, MARK_SIDE_MM), abs=0.001)


def test_a_mark_separates_by_colour_like_any_other_path(fonts: dict) -> None:
    """§6 vinyl separation comes free: a mark is a ``ScenePath``, so ``subset_by_color`` sees it."""
    scene = _scene(
        fonts,
        _text_object(text="Class", fill=WHITE, top=10),
        _mark_object(fill=GOLD, top=200),
    )
    assert scene.colors() == (WHITE, GOLD)

    gold_only = scene.subset_by_color(GOLD)
    assert len(gold_only.paths) == 1
    assert _bbox(gold_only.paths[0].path_d)[1] == pytest.approx(200.0, abs=0.001)


def test_an_unresolvable_mark_raises_rather_than_rendering_nothing(fonts: dict) -> None:
    """A missing reference must fail loudly — a silently absent mark is a wrong print file."""
    with pytest.raises(SceneError, match="no clip-art geometry injected"):
        _scene(fonts, _mark_object(clipArtId=999))
    with pytest.raises(SceneError, match="no usable clipArtId"):
        _scene(fonts, _mark_object(clipArtId=None))


def test_a_collapsed_mark_inks_nothing(fonts: dict) -> None:
    """Zero scale draws nothing, exactly as a zero font size does."""
    assert _scene(fonts, _mark_object(scaleX=0)).paths == ()
    assert _scene(fonts, _mark_object(visible=False)).paths == ()


def test_a_mark_is_outlines_only(fonts: dict) -> None:
    """Rule 1: nothing live reaches an artefact — a mark is path data, like every glyph."""
    svg = _scene(fonts, _mark_object(), _text_object(text="Class", top=300)).to_svg()
    root = ElementTree.fromstring(svg)

    assert root.findall(f".//{SVG_NS}text") == []
    assert root.findall(f".//{SVG_NS}image") == []
    assert root.findall(f".//{SVG_NS}use") == []
    assert len(root.findall(f"{SVG_NS}path")) == 2


def test_a_marks_area_counts_every_contour_whatever_its_winding(fonts: dict) -> None:
    """§4: a mark's ink is its contours' magnitudes, not their signed sum.

    A glyph can be measured by the signed sum because a font winds its counters against its outer
    contour, so the hole in an "o" subtracts correctly. Clip art comes from whatever drawing tool
    the shop exported from, and contour direction there is arbitrary — two separate shapes wound in
    opposite directions are the ordinary case, not a hole. Measured with the signed sum they cancel
    to **zero**, and the mark would be priced as laying down no ink at all.
    """
    # One 10 mm square, then the same square beside a second one wound the other way round.
    clockwise = "M0 0H10V10H0Z"
    opposed = "M0 0H10V10H0Z M20 0V10H30V0Z"

    one = build_scene(
        {"objects": [_mark_object(clipArtId=1)]},
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts=fonts,
        clip_art={1: clockwise},
    ).paths[0]
    two = build_scene(
        {"objects": [_mark_object(clipArtId=1)]},
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts=fonts,
        clip_art={1: opposed},
    ).paths[0]

    assert one.area_mm2 == pytest.approx(100.0, abs=0.01)
    assert two.area_mm2 == pytest.approx(200.0, abs=0.01)  # not 0.0 — both squares get ink
