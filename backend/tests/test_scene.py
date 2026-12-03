"""``canvas_json`` → SVG scene reconstruction (SPEC §6 / §5.4 / §5.5, Phase-4 T6).

DB-free unit tests for the shared scene every output family consumes. Every geometric claim is
asserted by **re-parsing the emitted vector** — the path ``d`` string through a ``BoundsPen``, the
SVG through an XML parser — never by eye (the §14-non-negotiable rule for the production pipeline).
No output artefact may contain a live text object (Rule 1), and no extent may come from a
client-supplied width (Rule 3 / §5.8 item 5); both are asserted directly.
"""

from __future__ import annotations

import uuid
from io import BytesIO
from xml.etree import ElementTree

import pytest
from app.core.fabric import CLIP_ART_TYPES, IMAGE_TYPES, SUPPORTED_OBJECT_TYPES
from app.core.panels import PanelRole, canvas_size, panel_layout, side_panel_spec
from app.services.render import fonts as render_fonts
from app.services.render.curve import arc_for
from app.services.render.scene import (
    FABRIC_FONT_SIZE_MULT,
    ImageSource,
    Scene,
    SceneError,
    build_scene,
    path_bounds,
    single_line_width_mm,
    text_ink_bound,
)
from app.services.render.shaping import text_extent
from app.services.render.stroke import stroke_outline
from fontTools.misc.transform import Transform
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.svgLib import parse_path
from PIL import Image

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

# A customer image (§5.7, Phase-5 T10). The canvas carries the **reference**; the pixels are
# injected by the caller from the `UploadedAsset` row, so the fixture supplies both halves.
IMAGE_ASSET_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
# Fabric holds a raster's intrinsic pixel count in width/height, so an object at scale 1 is that
# many millimetres across in this canvas (§5.4) — which keeps every placement assertion exact.
IMAGE_WIDTH_PX = 120
IMAGE_HEIGHT_PX = 60


def png_bytes(width: int, height: int, color: tuple[int, int, int] = (200, 30, 30)) -> bytes:
    """A real, decodable PNG — the artefact assertions rasterise these, so they must be genuine."""
    buffer = BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


IMAGE_SOURCE = ImageSource(mime="image/png", data=png_bytes(IMAGE_WIDTH_PX, IMAGE_HEIGHT_PX))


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


def _scene(fonts: dict, *objects: dict, images: dict | None = None) -> Scene:
    return build_scene(
        {"objects": list(objects)},
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts=fonts,
        clip_art={MARK_ID: MARK_PATH},
        images=images,
    )


def _image_object(**overrides: object) -> dict:
    """A placed customer image: an `assetId` reference plus placement (Phase-5 T10).

    ``src`` is deliberately present *and* deliberately nonsense — every assertion that follows holds
    despite it, because neither tier ever reads it.
    """
    obj: dict = {
        "type": "Image",
        "assetId": str(IMAGE_ASSET_ID),
        "src": "http://169.254.169.254/latest/meta-data/",
        "left": 0,
        "top": 0,
        "width": IMAGE_WIDTH_PX,
        "height": IMAGE_HEIGHT_PX,
        "scaleX": 1,
        "scaleY": 1,
        "angle": 0,
    }
    obj.update(overrides)
    return obj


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


def _points(path_d: str) -> list[tuple[float, float]]:
    """Every coordinate in an emitted path — the raw vector re-parsed, never eyeballed (§14)."""
    pen = RecordingPen()
    parse_path(path_d, pen)
    return [point for _, args in pen.value for point in args if isinstance(point, tuple)]


def _contour_starts(path_d: str) -> list[tuple[float, float]]:
    """Where each contour of an emitted path begins, in emission order — the glyph sequence."""
    pen = RecordingPen()
    parse_path(path_d, pen)
    return [args[0] for op, args in pen.value if op == "moveTo"]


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


def test_arabic_wraps_on_its_shaped_width_not_on_its_isolated_glyphs(fonts: dict) -> None:
    """A box that hugs the shaped run must not be re-wrapped here (§5.8-5, ADR-001; 2026-08-28).

    ``_wrap`` used to sum each grapheme's *isolated* advance, which for Arabic overshoots the
    joined run by 15-40 %. A four-letter name in a box the editor sized to hold it was therefore
    broken onto a second line, mid-word — a print file that reads differently from the approved
    proof, and a phantom line whose ink lands off the platen.
    """
    text, font_size = "خريج", 50.0
    font = fonts["Cairo"]

    def advance(value: str) -> float:
        return text_extent(value, font, font_size_mm=font_size, direction="rtl").advance_mm

    # The width `ShapedTextbox` reports and `autoFitWidth` gives the box: the widest prefix (its
    # char bounds are clamped monotonic) plus the editor's 2 mm caret slack.
    box = max(advance(text[: i + 1]) for i in range(len(text))) + 2.0
    isolated_sum = sum(advance(char) for char in text)
    assert isolated_sum > box  # the summing wrap broke this line; the shaped one must not

    scene = _scene(
        fonts,
        _text_object(
            text=text,
            fontFamily="Cairo",
            fontSize=font_size,
            width=box,
            direction="rtl",
            textAlign="right",
        ),
    )

    assert [path.text for path in scene.paths] == [text]


def test_the_one_line_width_is_the_widest_prefix_not_the_whole_run(fonts: dict) -> None:
    """What :func:`single_line_width_mm` exists to answer, and why it is not the run's advance.

    The wrap is greedy and measures **prefixes**, and a shaped Arabic advance is not monotonic in
    prefix length: «فاطمة القذافي» in the seeded Amiri shapes narrower as a whole than one of its
    own prefixes, because the final letter changes the joining form before it. A box hugged to the
    whole run therefore breaks the line one letter from its end — which is exactly what a
    graduate's stole did before T16 sized the derived box with this function.
    """
    text, font_size = "فاطمة القذافي", 50.0
    font = fonts["Amiri"]
    whole = text_extent(text, font, font_size_mm=font_size, direction="rtl").advance_mm
    needed = single_line_width_mm(
        text,
        font,
        font_size_mm=font_size,
        direction="rtl",
        letter_spacing_mm=0.0,
        split_by_grapheme=True,
    )

    # The claim, measured rather than asserted in prose: a prefix really is wider than the whole.
    assert needed > whole

    # And the number it returns is sufficient: at that width the renderer keeps one line, while at
    # the whole run's advance — the obvious wrong answer — it does not.
    def lines(box_width: float) -> list[str]:
        scene = _scene(
            fonts,
            _text_object(
                text=text,
                fontFamily="Amiri",
                fontSize=font_size,
                width=box_width,
                direction="rtl",
                textAlign="right",
                splitByGrapheme=True,
            ),
        )
        return [path.text for path in scene.paths]

    assert lines(needed) == [text]
    assert lines(whole) != [text]


def test_the_one_line_width_of_an_empty_string_is_zero(fonts: dict) -> None:
    """There is nothing to hold, and the caller's own floor is what makes the box usable."""
    assert (
        single_line_width_mm(
            "",
            fonts["Amiri"],
            font_size_mm=50.0,
            direction="rtl",
            letter_spacing_mm=0.0,
            split_by_grapheme=True,
        )
        == 0.0
    )


def test_subset_by_panel_re_origins_one_pressing(fonts: dict) -> None:
    """Each panel is pressed as its own job, so its artefacts are its own page (§6, §5.4).

    The split has to produce something indistinguishable from a single-panel design's scene — that
    is what lets the sublimation, vinyl, proof and job-sheet renderers stay panel-agnostic.
    """
    layout = panel_layout(
        (
            side_panel_spec(PanelRole.left, WIDTH_MM, HEIGHT_MM),
            side_panel_spec(PanelRole.right, WIDTH_MM, HEIGHT_MM),
        ),
        gap_mm=40,
    )
    left_panel, right_panel = layout
    canvas_width, canvas_height = canvas_size(layout)

    scene = build_scene(
        {
            "objects": [
                _text_object(text="Left", left=20, top=100),
                _text_object(text="Right", left=right_panel.left_mm + 20, top=100),
            ]
        },
        width_mm=canvas_width,
        height_mm=canvas_height,
        fonts=fonts,
        clip_art={},
    )
    assert len(scene.paths) == 2

    left = scene.subset_by_panel(left_panel)
    right = scene.subset_by_panel(right_panel)

    # One pressing each, and each page is a panel — not the whole garment.
    assert [path.text for path in left.paths] == ["Left"]
    assert [path.text for path in right.paths] == ["Right"]
    assert (left.width_mm, left.height_mm) == (WIDTH_MM, HEIGHT_MM)
    assert (right.width_mm, right.height_mm) == (WIDTH_MM, HEIGHT_MM)

    # The second panel's ink is re-origined: on its own page it starts 20 mm in, exactly as the
    # first panel's does, with the panel offset removed rather than baked in.
    assert _bbox(right.paths[0].path_d)[0] == pytest.approx(
        _bbox(left.paths[0].path_d)[0], abs=1e-6
    )
    for panel_scene in (left, right):
        min_x, min_y, max_x, max_y = _bbox(panel_scene.paths[0].path_d)
        assert 0 <= min_x and max_x <= WIDTH_MM
        assert 0 <= min_y and max_y <= HEIGHT_MM


def test_subset_by_panel_drops_ink_belonging_to_another_panel(fonts: dict) -> None:
    layout = panel_layout(
        (
            side_panel_spec(PanelRole.left, WIDTH_MM, HEIGHT_MM),
            side_panel_spec(PanelRole.right, WIDTH_MM, HEIGHT_MM),
        ),
        gap_mm=40,
    )
    canvas_width, canvas_height = canvas_size(layout)
    scene = build_scene(
        {"objects": [_text_object(text="Only left", left=20, top=100)]},
        width_mm=canvas_width,
        height_mm=canvas_height,
        fonts=fonts,
        clip_art={},
    )

    # An empty panel yields an empty scene — production skips it rather than pressing a blank.
    assert scene.subset_by_panel(layout[1]).paths == ()
    assert len(scene.subset_by_panel(layout[0]).paths) == 1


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
    for tag in SUPPORTED_OBJECT_TYPES - CLIP_ART_TYPES - IMAGE_TYPES:
        assert _scene(fonts, _text_object(type=tag)).paths, f"{tag} should have reached the builder"
    for tag in CLIP_ART_TYPES:
        assert _scene(fonts, _mark_object(type=tag)).paths, f"{tag} should have reached the builder"
    # A raster reaches a different builder and produces no path at all, so "did it build" is asked
    # of the scene's images (Phase-5 T10).
    for tag in IMAGE_TYPES:
        built = _scene(fonts, _image_object(type=tag), images={IMAGE_ASSET_ID: IMAGE_SOURCE})
        assert built.images, f"{tag} should have reached the builder"

    with pytest.raises(SceneError, match="capability registry"):
        _scene(fonts, _text_object(type="polygon"))


def test_unreconstructable_designs_raise_loudly(fonts: dict) -> None:
    with pytest.raises(SceneError, match="no verified server font"):
        _scene(fonts, _text_object(fontFamily="Comic Sans"))
    with pytest.raises(SceneError, match="unsupported type"):
        _scene(fonts, {"type": "Polygon", "left": 0, "top": 0, "points": []})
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


# --- Text stroke (Phase-5 T6) -------------------------------------------------


def test_a_stroked_object_emits_the_stroke_under_the_fill(fonts: dict) -> None:
    """§5.7/Q6: a stroked letter is **two** paths — the stroke silhouette, then the fill on top.

    Order is the manufacturing instruction: the stroke layer is pressed first, the fill lands over
    it, so only the border shows. Both are ordinary filled paths in their own colour, which is what
    lets vinyl separate them into two cut files with no stroke-specific code (§6 — a cutter cannot
    interpret a `stroke` attribute).
    """
    scene = _scene(fonts, _text_object(text="Grad", fill=WHITE, stroke=GOLD, strokeWidth=2))

    assert len(scene.paths) == 2
    stroke, fill = scene.paths
    assert stroke.fill == GOLD
    assert fill.fill == WHITE
    # Both belong to the same design object — they are one letter, cut twice.
    assert stroke.object_index == fill.object_index == 0
    # Rule 1: the stroke carries no text, so nothing can mistake it for a live text object.
    assert stroke.text == ""


def test_the_stroke_silhouette_surrounds_the_fill_by_the_half_width(fonts: dict) -> None:
    """Fabric centres a stroke on the outline, so a 6 mm stroke shows 3 mm outside the glyph.

    Asserted by re-parsing both emitted paths and comparing extents, never by eye.
    """
    scene = _scene(fonts, _text_object(text="Grad", fill=WHITE, stroke=GOLD, strokeWidth=6))
    stroke_box = _bbox(scene.paths[0].path_d)
    fill_box = _bbox(scene.paths[1].path_d)

    for axis in (0, 1):  # min_x / min_y grew outward (down), max_x / max_y outward (up)
        assert stroke_box[axis] == pytest.approx(fill_box[axis] - 3.0, abs=0.1)
        assert stroke_box[axis + 2] == pytest.approx(fill_box[axis + 2] + 3.0, abs=0.1)


def test_every_stroke_contour_is_closed(fonts: dict) -> None:
    """§6: the cut file needs closed outlines, so the silhouette holds no open polyline."""
    scene = _scene(fonts, _text_object(text="Nibras", fill=WHITE, stroke=GOLD, strokeWidth=3))
    stroke_d = scene.paths[0].path_d

    subpaths = [chunk for chunk in stroke_d.split("M") if chunk.strip()]
    assert subpaths
    for subpath in subpaths:
        assert subpath.rstrip().endswith("Z")


def test_the_stroke_is_placed_by_the_same_transform_as_its_fill(fonts: dict) -> None:
    """Rotating and scaling the object must carry the border with the glyph, not leave it behind."""
    upright = _scene(fonts, _text_object(text="Grad", stroke=GOLD, strokeWidth=3, left=40, top=200))
    turned = _scene(
        fonts,
        _text_object(text="Grad", stroke=GOLD, strokeWidth=3, left=40, top=200, angle=90),
    )

    # A 90° turn about the object origin swaps the extents' roles — if the stroke were placed with a
    # different (or no) transform, its box would not move with the fill's.
    upright_stroke, upright_fill = (_bbox(path.path_d) for path in upright.paths)
    turned_stroke, turned_fill = (_bbox(path.path_d) for path in turned.paths)

    assert turned_stroke != upright_stroke
    # The stroke keeps the same margin around its fill after the rotation.
    assert turned_stroke[0] == pytest.approx(turned_fill[0] - 1.5, abs=0.1)
    assert upright_stroke[0] == pytest.approx(upright_fill[0] - 1.5, abs=0.1)


def test_scaling_scales_the_stroke_with_the_glyph(fonts: dict) -> None:
    """Fabric does not set `strokeUniform` on design text, so the border scales with the object —
    and the server must reproduce that, or the editor and the cut file disagree about the border."""
    scene = _scene(fonts, _text_object(text="Grad", stroke=GOLD, strokeWidth=2, scaleX=3, scaleY=3))
    stroke_box = _bbox(scene.paths[0].path_d)
    fill_box = _bbox(scene.paths[1].path_d)

    # 2 mm nominal → 1 mm half-width → 3 mm at 3× scale.
    assert stroke_box[0] == pytest.approx(fill_box[0] - 3.0, abs=0.15)


def test_the_stroke_area_is_the_band_it_adds(fonts: dict) -> None:
    """§4: the stroke is priced as `perimeter × width`, the ink the fill layer does not already lay.

    Measuring the silhouette's own area instead would re-charge the whole glyph interior a second
    time, so a stroked letter would cost roughly twice what it should.
    """
    thin = _scene(fonts, _text_object(text="Grad", fill=WHITE, stroke=GOLD, strokeWidth=2))
    thick = _scene(fonts, _text_object(text="Grad", fill=WHITE, stroke=GOLD, strokeWidth=4))

    # The band is `perimeter × width`, so doubling the width doubles the stroke's priced area…
    assert thick.paths[0].area_mm2 == pytest.approx(thin.paths[0].area_mm2 * 2, rel=1e-6)
    # …while the fill underneath is untouched — the glyph interior is charged exactly once.
    assert thick.paths[1].area_mm2 == pytest.approx(thin.paths[1].area_mm2, rel=1e-9)

    # And the constant of proportionality is the outline's own perimeter, not the silhouette's area
    # (which would re-charge the whole glyph interior a second time).
    perimeter = stroke_outline(thin.paths[1].path_d, 0.0).source_perimeter_mm
    assert thin.paths[0].area_mm2 == pytest.approx(perimeter * 2, rel=0.02)


def test_a_stroked_mark_gets_the_same_treatment(fonts: dict) -> None:
    """Clip art strokes through the identical code path — one rule, not two (§5.7)."""
    scene = _scene(fonts, _mark_object(fill=GOLD, stroke=WHITE, strokeWidth=4))

    assert len(scene.paths) == 2
    stroke, fill = scene.paths
    assert stroke.fill == WHITE
    assert fill.fill == GOLD
    # The 40 mm square grows 2 mm on each side.
    assert _bbox(stroke.path_d) == pytest.approx((-2.0, -2.0, 42.0, 42.0), abs=0.05)


def test_a_stroke_colour_with_no_width_inks_nothing(fonts: dict) -> None:
    """Fabric paints a stroke only when both a colour and a width are set — so a width of 0 must not
    add a cut layer (and must not quietly add a press pass the customer never asked for)."""
    scene = _scene(fonts, _text_object(text="Grad", fill=WHITE, stroke=GOLD, strokeWidth=0))

    assert len(scene.paths) == 1
    assert scene.paths[0].fill == WHITE


def test_an_unstroked_design_is_unchanged_by_t6(fonts: dict) -> None:
    """The regression guard: T6 must not alter a single existing design.

    A stroked object collects its silhouettes separately and returns them ahead of the fills; for an
    unstroked object that list is empty, so the emitted paths — order, geometry and area — are
    exactly what Phase 4 produced. Asserted against the same design with those properties absent.
    """
    without_props = _scene(
        fonts,
        _text_object(text="Class of 2026", left=20, top=100),
        _mark_object(left=60, top=400),
    )
    with_inert_props = _scene(
        fonts,
        _text_object(text="Class of 2026", left=20, top=100, stroke=None, strokeWidth=0),
        _mark_object(left=60, top=400, stroke="", strokeWidth=0),
    )

    assert without_props.to_svg() == with_inert_props.to_svg()
    assert [(p.fill, p.path_d, p.area_mm2) for p in without_props.paths] == [
        (p.fill, p.path_d, p.area_mm2) for p in with_inert_props.paths
    ]


# --- The back panel: wrapping is the point there (§5.4 line policy, step 3; 2026-08-28) --------

# "Congratulations to the graduates, class of 2026" — a realistic yoke line, and long enough at
# 60 mm to need two lines on the 450 mm back panel.
BACK_PANEL_MM = 450.0
YOKE_TEXT = "مبروك للخريجين دفعة ٢٠٢٦"


def test_back_panel_arabic_wraps_at_the_word_boundary_a_shaped_measure_predicts(
    fonts: dict,
) -> None:
    """The wrap point is decided by the **shaped run**, and it lands between words (§5.8-5).

    The back panel is the one place wrapping is a feature rather than a failure, so its break point
    has to be right. ``splitByGrapheme`` is off there, which makes the tokens words; each candidate
    line is then measured as one shaped run, so the break falls exactly where the ink runs out.

    The assertion is pinned to arithmetic, not to a snapshot: "مبروك للخريجين" measures 372.8 mm at
    60 mm and fits the 450 mm panel, and adding "دفعة" takes it to 524.2 mm, which does not.
    """
    font_size = 60.0
    font = fonts["Cairo"]

    def advance(value: str) -> float:
        return text_extent(value, font, font_size_mm=font_size, direction="rtl").advance_mm

    words = YOKE_TEXT.split(" ")
    assert advance(" ".join(words[:2])) < BACK_PANEL_MM < advance(" ".join(words[:3]))

    scene = build_scene(
        {
            "objects": [
                _text_object(
                    text=YOKE_TEXT,
                    fontFamily="Cairo",
                    fontSize=font_size,
                    width=BACK_PANEL_MM,
                    left=0,
                    top=0,
                    direction="rtl",
                    textAlign="center",
                    # The back panel's line policy: break at words, not mid-word.
                    splitByGrapheme=False,
                )
            ]
        },
        width_mm=BACK_PANEL_MM,
        height_mm=BACK_PANEL_MM,
        fonts=fonts,
        clip_art={},
    )

    # Two lines, split between the second and third word — never inside one.
    assert [path.text for path in scene.paths] == ["مبروك للخريجين", "دفعة ٢٠٢٦"]
    # Wrapping splits the source text; it never invents, drops or reorders a word.
    assert " ".join(path.text for path in scene.paths).split() == words
    # Every line's ink stays inside the panel — the point of breaking at all.
    for path in scene.paths:
        min_x, _, max_x, _ = _bbox(path.path_d)
        assert 0 <= min_x and max_x <= BACK_PANEL_MM


def test_the_back_panel_wrap_is_not_the_isolated_glyph_sum(fonts: dict) -> None:
    """The ADR-001 guard, on the panel where wrapping actually happens.

    Summing each word's isolated advance over-measures Arabic, so a per-character wrap would break
    "مبروك للخريجين" onto two lines when it comfortably fits one. Asserting the sum *would* have
    broken it is what stops this test passing by accident if the measurement regresses.
    """
    font_size = 60.0
    font = fonts["Cairo"]
    first_two = "مبروك للخريجين"

    shaped = text_extent(first_two, font, font_size_mm=font_size, direction="rtl").advance_mm
    isolated = sum(
        text_extent(char, font, font_size_mm=font_size, direction="rtl").advance_mm
        for char in first_two
    )

    assert shaped < BACK_PANEL_MM < isolated


# --- Curved/arc text, Latin only (SPEC §5.7, §5.8 item 4, Phase-5 T7) ---------------------------


def test_a_straight_object_is_untouched_by_the_curve_branch(fonts: dict) -> None:
    """The regression that matters most: curves must cost straight text nothing.

    `curvature` absent, zero, or malformed all mean *no arc*, and all three must take the original
    layout path and emit the identical bytes — not "the same to a tolerance".
    """
    baseline = _scene(fonts, _text_object(text="Nibras", left=20, top=100))
    for payload in ({}, {"curvature": 0}, {"curvature": 0.0}, {"curvature": "wobbly"}):
        scene = _scene(fonts, _text_object(text="Nibras", left=20, top=100, **payload))
        assert scene.paths == baseline.paths


def test_a_curved_line_emits_one_path_carrying_the_whole_line(fonts: dict) -> None:
    """A `ScenePath` is one laid-out *line*, curved or not — §6's personalisation list needs it.

    Placing glyph by glyph must not shatter the line into one path per character, which would turn a
    name into forty entries in `document.design_text_lines`.
    """
    scene = _scene(fonts, _text_object(text="Nibras", left=20, top=100, curvature=60))
    assert len(scene.paths) == 1
    assert scene.paths[0].text == "Nibras"
    assert scene.paths[0].fill == WHITE
    assert scene.paths[0].object_index == 0


def test_curved_glyph_outlines_lie_on_the_arc(fonts: dict) -> None:
    """The §5.7 claim, measured by re-parsing the emitted vector: the ink follows the arc.

    Every drawn point sits within one em of the arc — the band a baseline-anchored glyph occupies —
    while the *flat* baseline it would otherwise have been laid on is left far behind at the ends.
    """
    font_size = 20.0
    obj = _text_object(
        text="Nibras Al Ilm", fontSize=font_size, left=20, top=100, width=200, curvature=100
    )
    scene = _scene(fonts, obj)
    arc = arc_for(200.0, 100)
    assert arc is not None

    # The arc in absolute canvas mm: the object's placement, plus the apex offset Fabric's
    # `pathOffset` centring implies (one line, so the box is one em box tall).
    apex_x, apex_y = arc.apex_in(200.0, font_size * FABRIC_FONT_SIZE_MULT)
    samples = [arc.point_at(200.0 * i / 400) for i in range(401)]
    curve_points = [(20 + apex_x + x, 100 + apex_y + y) for x, y, _ in samples]

    drawn = _points(scene.paths[0].path_d)
    assert drawn, "the curved line inked nothing"
    for point in drawn:
        nearest = min((point[0] - cx) ** 2 + (point[1] - cy) ** 2 for cx, cy in curve_points) ** 0.5
        assert nearest <= font_size * FABRIC_FONT_SIZE_MULT

    # ...and in the right order (Phase-5 T8). Each contour is projected onto the arc and the run is
    # required to travel forward along it: the whole width of the arc from first contour to last,
    # never doubling back by more than the ~2 mm a glyph's own contours sit apart (an "i" draws its
    # dot after its stem). A reversed run, or one wrapped past the path end, fails here.
    distances = [
        min(
            range(len(curve_points)),
            key=lambda i: (
                (start[0] - curve_points[i][0]) ** 2 + (start[1] - curve_points[i][1]) ** 2
            ),
        )
        * (200.0 / 400)
        for start in _contour_starts(scene.paths[0].path_d)
    ]
    steps = zip(distances, distances[1:], strict=False)
    assert all(later >= earlier - 2.0 for earlier, later in steps)
    assert distances[-1] - distances[0] > 80.0

    # And it is genuinely curved: the ink reaches far above the flat baseline the same object would
    # have used, which is exactly what the flat-box bounds check could not see.
    flat_baseline_y = 100 + font_size * FABRIC_FONT_SIZE_MULT
    assert _bbox(scene.paths[0].path_d)[1] < flat_baseline_y - font_size


def test_curving_moves_ink_the_flat_box_never_reported(fonts: dict) -> None:
    """The T7 bounds claim: a curve changes the measured extent, in the bend's direction."""
    straight = _scene(fonts, _text_object(text="Nibras Al Ilm", left=20, top=100, width=200))
    arched = _scene(
        fonts, _text_object(text="Nibras Al Ilm", left=20, top=100, width=200, curvature=80)
    )
    dipped = _scene(
        fonts, _text_object(text="Nibras Al Ilm", left=20, top=100, width=200, curvature=-80)
    )

    flat = _bbox(straight.paths[0].path_d)
    up = _bbox(arched.paths[0].path_d)
    down = _bbox(dipped.paths[0].path_d)

    assert up[1] < flat[1]  # an arch reaches higher than the flat line ever did
    assert down[3] > flat[3]  # a dip reaches lower
    assert up[3] - up[1] > flat[3] - flat[1]  # and both are taller overall
    assert down[3] - down[1] > flat[3] - flat[1]


def test_an_arch_splays_its_letters_outward_where_a_dip_pulls_them_in(fonts: dict) -> None:
    """Each glyph stands perpendicular to the arc, so the curve's *sign* changes the run width.

    Not an incidental detail — it is why the bounds check has to be path-aware in both axes, not
    just vertically. An arch points its letters away from the circle's centre and spreads them; a
    dip points them inward and pulls them together. Both are narrower than the flat line, whose
    full advance runs straight along x.
    """
    flat = _bbox(
        _scene(fonts, _text_object(text="Nibras", left=20, top=100, width=200)).paths[0].path_d
    )
    arch = _bbox(
        _scene(fonts, _text_object(text="Nibras", left=20, top=100, width=200, curvature=70))
        .paths[0]
        .path_d
    )
    dip = _bbox(
        _scene(fonts, _text_object(text="Nibras", left=20, top=100, width=200, curvature=-70))
        .paths[0]
        .path_d
    )

    def width(box: tuple[float, float, float, float]) -> float:
        return box[2] - box[0]

    assert width(flat) > width(arch) > width(dip)


def test_a_curved_stroked_letter_still_cuts_as_two_layers(fonts: dict) -> None:
    """§5.7's decorative stroke survives the curve: one silhouette path, emitted under the fill."""
    scene = _scene(
        fonts,
        _text_object(
            text="Nibras", left=20, top=100, width=200, curvature=60, stroke=GOLD, strokeWidth=1.5
        ),
    )
    assert [path.fill for path in scene.paths] == [GOLD, WHITE]
    stroke_box, fill_box = (_bbox(path.path_d) for path in scene.paths)
    # The dilated silhouette surrounds the glyphs it borders, on the arc, in every direction.
    assert stroke_box[0] < fill_box[0] and stroke_box[1] < fill_box[1]
    assert stroke_box[2] > fill_box[2] and stroke_box[3] > fill_box[3]
    # It is one path per line, not one per grapheme, exactly like the fill.
    assert scene.paths[0].text == ""
    assert scene.paths[1].text == "Nibras"


def test_a_curved_object_is_still_placed_rotated_and_scaled(fonts: dict) -> None:
    """The arc composes with `_placement` — a curved side print is the common stole layout."""
    upright = _scene(fonts, _text_object(text="Nibras", left=60, top=300, width=200, curvature=60))
    turned = _scene(
        fonts, _text_object(text="Nibras", left=60, top=300, width=200, curvature=60, angle=90)
    )
    up_box, turned_box = _bbox(upright.paths[0].path_d), _bbox(turned.paths[0].path_d)
    # A quarter turn about the object's own left/top pivot swaps the extents.
    assert (turned_box[3] - turned_box[1]) == pytest.approx(up_box[2] - up_box[0], abs=0.5)
    assert (turned_box[2] - turned_box[0]) == pytest.approx(up_box[3] - up_box[1], abs=0.5)


def test_curved_arabic_is_refused_rather_than_shaped_grapheme_by_grapheme(fonts: dict) -> None:
    """§5.8 item 4 / ADR-001: the renderer refuses what it cannot reconstruct faithfully.

    Unreachable through the ordinary flow (`design_validation` rejects it as `design.arabic_curved`
    and the editor straightens the box on the first Arabic keystroke), but per-grapheme placement
    would shape Arabic in its isolated forms — the disconnected, reversed letterforms ADR-001 exists
    to prevent — so it must fail loudly instead of printing.
    """
    with pytest.raises(SceneError, match="curved Arabic"):
        _scene(
            fonts,
            _text_object(text="مبروك", fontFamily="Amiri", direction="rtl", curvature=50),
        )


# --- Curved text is one shaped run, placed along the arc (SPEC §6, §5.5, Phase-5 T8) ------------


def test_a_curved_line_lays_down_the_same_run_as_a_straight_one(fonts: dict) -> None:
    """T8's claim, measured on the emitted vector: the arc moves the glyphs, it does not re-shape.

    The line is shaped **once** and then split into placeable clusters, so a barely-curved line must
    put exactly the same contours, in the same order, at the same distances along the line as the
    straight render of the same string — including Roboto's ``ffl`` ligature and the kerning of
    ``AVATAR``. Shaping character by character, as the T7 curve did, breaks all three at once: the
    ligature never forms, and the run drifts nearly 6 mm long over this string.

    Only x is compared: Fabric centres a text path by the object's box (``pathOffset``), so a curved
    line's baseline deliberately sits higher than the straight one's — that is T7 geometry, not
    shaping.
    """
    text = "waffle AVATAR Wave"  # an ffl ligature, then Roboto's strongest kerning pairs
    straight = _scene(fonts, _text_object(text=text, left=20, top=100, width=200))
    # A 2 % arc: enough to take the curved branch, shallow enough that x is still comparable.
    curved = _scene(fonts, _text_object(text=text, left=20, top=100, width=200, curvature=2))

    straight_starts = _contour_starts(straight.paths[0].path_d)
    curved_starts = _contour_starts(curved.paths[0].path_d)

    # Same contours, same order — a lost ligature would change the count, a mis-ordered run the
    # sequence, and a per-character advance the positions.
    assert len(curved_starts) == len(straight_starts)
    for (curved_x, _), (straight_x, _) in zip(curved_starts, straight_starts, strict=True):
        assert curved_x == pytest.approx(straight_x, abs=0.5)

    # The guard that stops this passing by accident: the measurement T8 replaced is an order of
    # magnitude outside that tolerance, so per-character shaping cannot satisfy the loop above.
    font = fonts["Roboto"]
    shaped = text_extent(text, font, font_size_mm=20.0, direction="ltr").advance_mm
    isolated = sum(
        text_extent(char, font, font_size_mm=20.0, direction="ltr").advance_mm for char in text
    )
    assert isolated - shaped > 5.0


def test_a_curved_artefact_carries_no_live_text(fonts: dict) -> None:
    """Rule 1 / §6 on the curve specifically: outlines only — no `<text>`, and no `textPath`.

    A cutter cannot follow a `textPath`, and a live glyph is one the press can re-shape; the arc is
    the one feature where emitting a path *for* the text to ride would have been the easy answer.
    """
    svg = _scene(
        fonts, _text_object(text="Nibras Al Ilm", left=20, top=100, width=200, curvature=70)
    ).to_svg()
    root = ElementTree.fromstring(svg)

    assert root.findall(f".//{SVG_NS}text") == []
    assert root.findall(f".//{SVG_NS}tspan") == []
    assert root.findall(f".//{SVG_NS}textPath") == []
    assert "<text" not in svg and "textPath" not in svg
    # And it is not empty: the arc is present as ordinary filled outline geometry.
    assert len(root.findall(f"{SVG_NS}path")) == 1


# --- §5.7 customer images (Phase-5 T10) ----------------------------------------------------
#
# A raster is the one kind of content that is *not* outlined vector geometry, so these assert the
# two things that follow from that: the placement is exact at true mm (re-read off the emitted
# `<image>`, never by eye), and nothing about it weakens Rule 1 for the text beside it.


def _image_scene(fonts: dict, *objects: dict) -> Scene:
    return _scene(fonts, *objects, images={IMAGE_ASSET_ID: IMAGE_SOURCE})


def _emitted_image(scene: Scene) -> ElementTree.Element:
    root = ElementTree.fromstring(scene.to_svg())
    nodes = root.findall(f"{SVG_NS}image")
    assert len(nodes) == 1, f"expected exactly one <image>, got {len(nodes)}"
    return nodes[0]


def _matrix(node: ElementTree.Element) -> Transform:
    raw = node.get("transform", "")
    assert raw.startswith("matrix(") and raw.endswith(")"), raw
    return Transform(*(float(part) for part in raw[len("matrix(") : -1].split(",")))


def test_an_image_is_placed_at_true_millimetres(fonts: dict) -> None:
    """The emitted raster occupies exactly the box the design placed it in (§5.4, §6).

    Asserted by re-parsing the ``<image>`` element and pushing its own local box through its own
    matrix — the same discipline every path assertion in this file follows. A transfer that is
    "about the right size" wastes a stole.
    """
    placed = _image_scene(fonts, _image_object(left=30, top=200, scaleX=0.5, scaleY=0.5))
    node = _emitted_image(placed)

    assert float(node.get("width")) == IMAGE_WIDTH_PX
    assert float(node.get("height")) == IMAGE_HEIGHT_PX
    # `preserveAspectRatio="none"` makes the box authoritative: the placement is what the customer
    # set and what the §5.7 DPI rule was checked against, so it must not be letterboxed.
    assert node.get("preserveAspectRatio") == "none"

    matrix = _matrix(node)
    top_left = matrix.transformPoint((0.0, 0.0))
    bottom_right = matrix.transformPoint((float(IMAGE_WIDTH_PX), float(IMAGE_HEIGHT_PX)))
    assert top_left == pytest.approx((30.0, 200.0))
    assert bottom_right == pytest.approx((30.0 + 60.0, 200.0 + 30.0))


def test_an_images_placed_size_survives_rotation(fonts: dict) -> None:
    """The printed size is the transformed basis vectors, not the bounding box.

    This is what the §5.7 DPI check divides by, so it has to be the size the press lays down. A
    45°-turned 60 x 30 mm image occupies a ~64 mm-wide box and still prints 60 mm across; measuring
    the box would under-report the resolution and refuse a placement that prints fine.
    """
    turned = _image_scene(fonts, _image_object(scaleX=0.5, scaleY=0.5, angle=45)).images[0]
    assert turned.placed_width_mm == pytest.approx(60.0)
    assert turned.placed_height_mm == pytest.approx(30.0)
    # Area is rotation-invariant too — the §4 coverage price must not change with an angle.
    assert turned.area_mm2 == pytest.approx(60.0 * 30.0)

    minimum_x, minimum_y, maximum_x, maximum_y = turned.bounds()
    assert maximum_x - minimum_x > 60.0, "a turned box really is wider than the print"
    assert maximum_y - minimum_y > 30.0


def test_an_image_carries_no_client_url_into_the_artefact(fonts: dict) -> None:
    """Rule 3: the object's ``src`` is never read, so it never reaches a print file.

    ``_image_object`` sets ``src`` to a link-local metadata address. The scene builds, and the
    emitted SVG references the **injected bytes** as a ``data:`` URI — no ``http`` anywhere. The
    SSRF case is closed by nothing fetching a client URL, not by recognising a bad one.
    """
    svg = _image_scene(fonts, _image_object()).to_svg()
    assert "169.254.169.254" not in svg
    assert "http://" not in svg.replace('xmlns="http://www.w3.org/2000/svg"', "").replace(
        'xmlns:xlink="http://www.w3.org/1999/xlink"', ""
    ).replace('xmlns:ev="http://www.w3.org/2001/xml-events"', "")

    href = _emitted_image(_image_scene(fonts, _image_object())).get(
        "{http://www.w3.org/1999/xlink}href"
    )
    assert href.startswith("data:image/png;base64,")


def test_an_image_needs_its_reference_and_its_bytes(fonts: dict) -> None:
    """Both halves fail loudly — never an artefact quietly missing the customer's photograph."""
    with pytest.raises(SceneError, match="no usable assetId"):
        _image_scene(fonts, _image_object(assetId=None))
    with pytest.raises(SceneError, match="no image source injected"):
        _scene(fonts, _image_object())  # nothing injected at all
    with pytest.raises(SceneError, match="flipX"):
        _image_scene(fonts, _image_object(flipX=True))


def test_a_measurement_scene_cannot_be_emitted(fonts: dict) -> None:
    """A data-less source measures but must never become an artefact (Phase-5 T10).

    The validator builds scenes with metadata-only sources so a quote does not pull megabytes out of
    storage. Turning one of those into output would produce a transfer with a hole in it, so the
    emission refuses — the geometry is still fully measurable.
    """
    metadata_only = _scene(
        fonts, _image_object(), images={IMAGE_ASSET_ID: ImageSource(mime="image/png")}
    )
    assert metadata_only.images[0].placed_width_mm == pytest.approx(IMAGE_WIDTH_PX)
    with pytest.raises(SceneError, match="built for measurement"):
        metadata_only.to_svg()


def test_a_collapsed_or_hidden_image_inks_nothing(fonts: dict) -> None:
    """Zero scale and `visible: false` draw nothing, exactly as they do for a mark."""
    assert _image_scene(fonts, _image_object(scaleX=0)).images == ()
    assert _image_scene(fonts, _image_object(visible=False)).images == ()
    assert _image_scene(fonts, _image_object(width=0)).images == ()


def test_an_image_never_reaches_a_cut_file(fonts: dict) -> None:
    """A colour subset is structurally incapable of carrying a raster (§5.7, §6).

    Vinyl separates by fill and a raster has none; a cutter has nothing to do with pixels. The
    validator refuses the combination at quote, so this is belt and braces — but a cut file that
    *could* hold a bitmap is a cut file that could silently hold one.
    """
    mixed = _image_scene(fonts, _image_object(), _mark_object(top=400))
    assert mixed.images, "the fixture must actually carry a raster"
    assert mixed.subset_by_color(GOLD).images == ()


def test_an_image_stacks_where_the_design_put_it(fonts: dict) -> None:
    """Emission order follows ``object_index``, so text over a photograph stays over it.

    SVG paints in document order, so a raster appended last would cover the text a customer placed
    on top of it. Both orders are asserted, because getting one right by luck is the failure mode.
    """
    over = _image_scene(fonts, _text_object(text="Under"), _image_object(top=0))
    tags = [
        node.tag for node in ElementTree.fromstring(over.to_svg()) if node.tag != f"{SVG_NS}defs"
    ]
    assert tags == [f"{SVG_NS}path", f"{SVG_NS}image"]

    under = _image_scene(fonts, _image_object(top=0), _text_object(text="Over"))
    tags = [
        node.tag for node in ElementTree.fromstring(under.to_svg()) if node.tag != f"{SVG_NS}defs"
    ]
    assert tags == [f"{SVG_NS}image", f"{SVG_NS}path"]


def test_an_image_is_kept_or_dropped_by_the_panel_it_sits_on(fonts: dict) -> None:
    """A raster is ordinary ink for the per-panel split — one panel is one pressing (§6, §5.4)."""
    layout = panel_layout(
        (
            side_panel_spec(PanelRole.left, WIDTH_MM, HEIGHT_MM),
            side_panel_spec(PanelRole.right, WIDTH_MM, HEIGHT_MM),
        ),
        gap_mm=40,
    )
    left_panel, right_panel = layout
    canvas_width, canvas_height = canvas_size(layout)
    scene = build_scene(
        {"objects": [_image_object(left=10, top=10, scaleX=0.5, scaleY=0.5)]},
        width_mm=canvas_width,
        height_mm=canvas_height,
        fonts=fonts,
        images={IMAGE_ASSET_ID: IMAGE_SOURCE},
    )
    kept = scene.subset_by_panel(left_panel)
    assert len(kept.images) == 1
    # Re-origined to the panel's own top-left, like every path in the same subset.
    assert kept.images[0].bounds()[:2] == pytest.approx((10.0, 10.0))
    assert not kept.is_empty

    dropped = scene.subset_by_panel(right_panel)
    assert dropped.images == ()
    assert dropped.is_empty, "a panel with no ink of any kind is empty"


# --- The cheap ink bound (phase-7 T1) -----------------------------------------------------------


def _true_bounds(fonts: dict, obj: dict) -> tuple[float, float, float, float] | None:
    """What the renderer actually emits for one object — the answer the bound must contain."""
    scene = _scene(fonts, obj)
    boxes = [box for path in scene.paths if (box := path_bounds(path.path_d)) is not None]
    if not boxes:
        return None
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


# Straight text across the shapes the editor can produce: both scripts, every alignment, the four
# rotation presets and one off-axis angle, non-uniform scale, a §5.7 stroke, a wrapped box and an
# unbounded one.
_PLACEMENTS = [
    {},
    {"angle": 90},
    {"angle": 180},
    {"angle": 270},
    {"angle": 37},
    {"textAlign": "center"},
    {"textAlign": "right"},
    {"scaleX": 1.7, "scaleY": 0.6},
    {"stroke": "#ff0000", "strokeWidth": 3},
    {"width": 60},  # narrow enough to wrap
    {"width": 0},  # no box: the advance decides
    {"lineHeight": 1.5, "text": "Nibras\nAl-Ilm"},
    {"fontFamily": "Amiri", "text": "إبراهيم الشريف", "direction": "rtl", "angle": 90},
    {"fontFamily": "Cairo", "text": "دفعة النور", "direction": "rtl", "textAlign": "right"},
]


@pytest.mark.parametrize("overrides", _PLACEMENTS)
def test_the_cheap_bound_contains_what_the_renderer_emits(fonts: dict, overrides: dict) -> None:
    """The one property everything downstream of ``text_ink_bound`` rests on (phase-7 T1).

    It is an over-estimate by construction — a face's stored glyph box, a stroke charged as a box
    inflate, and a *rotated box* rather than the box of the rotated shape — and it is only ever used
    to prove ink is **inside** a panel. If it could come back tighter than the emitted geometry, a
    class roster could pass a row whose stole has no cut file, which is the defect T1 exists to end.

    Asserted against the emitted path ``d`` strings rather than against an internal number, because
    the emitted geometry is what ``subset_by_panel`` and the validator actually measure.
    """
    obj = _text_object(left=400, top=500, **overrides)
    bound = text_ink_bound(obj, fonts[str(obj["fontFamily"])])
    truth = _true_bounds(fonts, obj)
    if truth is None:
        assert bound is None
        return
    assert bound is not None
    assert bound.min_x_mm <= truth[0]
    assert bound.min_y_mm <= truth[1]
    assert bound.max_x_mm >= truth[2]
    assert bound.max_y_mm >= truth[3]


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_the_bound_is_tight_at_the_angles_a_stole_is_actually_printed_at(
    fonts: dict, angle: int
) -> None:
    """Loose enough to be safe, tight enough to be worth having.

    At an axis-aligned angle the only slack left is the face's glyph box and the emitted path's
    rounding, so on a tight-box face the bound is the answer — which is why a correctly placed
    sixty-row roster never reaches the expensive path. Stole prints are 0° and 90°; the off-axis
    case above is bounded but not tight, and it is rare by design (`ANGLE_PRESETS`).
    """
    obj = _text_object(left=400, top=500, angle=angle)
    bound = text_ink_bound(obj, fonts["Roboto"])
    truth = _true_bounds(fonts, obj)

    assert bound is not None and truth is not None
    for got, want in zip(
        (bound.min_x_mm, bound.min_y_mm, bound.max_x_mm, bound.max_y_mm), truth, strict=True
    ):
        assert got == pytest.approx(want, abs=0.01)


def test_curved_text_is_declined_rather_than_guessed(fonts: dict) -> None:
    """An arc is not the straight baseline this models, so it says so and the caller measures."""
    assert text_ink_bound(_text_object(curvature=60), fonts["Roboto"]) is None


@pytest.mark.parametrize(
    "overrides",
    [{"visible": False}, {"fontSize": 0}, {"text": ""}, {"text": "   "}, {"flipX": True}],
)
def test_an_object_with_no_ink_to_bound_declines(fonts: dict, overrides: dict) -> None:
    """``None`` means *ask the renderer*, never *it fits* — the caller must not read it as room."""
    assert text_ink_bound(_text_object(**overrides), fonts["Roboto"]) is None
