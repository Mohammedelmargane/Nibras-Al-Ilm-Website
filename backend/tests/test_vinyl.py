"""Vinyl cut files + weeding guide (SPEC §6, Phase-4 T8).

The §14-non-negotiable coverage for the second output family. Every geometric claim is asserted by
**re-parsing the emitted artefact** — the cut SVGs through an XML parser and a ``BoundsPen``, the
weeding-guide PDF through ``pypdf`` — never by eye. The separation (one colour per file), the
identical registration marks that let the layers be stacked, the heat-transfer mirror, and the
absence of any live text (Rule 1, including the guide's own legend) are each checked directly.
"""

from __future__ import annotations

import io
import uuid
from xml.etree import ElementTree

import pytest
from app.models.setting import Setting
from app.services.render import fonts as render_fonts
from app.services.render.scene import (
    ImageSource,
    Scene,
    SceneError,
    SceneImage,
    ScenePath,
    build_scene,
)
from app.services.render.vinyl import (
    LEGEND_INK,
    MARK_INSET_SETTING,
    MARK_SIZE_SETTING,
    MIRROR_CUT_SETTING,
    PRODUCTION_CHROME,
    VinylProfile,
    load_vinyl_profile,
    render_vinyl_cut_files,
    render_weeding_guide_pdf,
    weeding_guide_scene,
)
from fontTools.misc.transform import Transform
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path
from pypdf import PdfReader
from scripts.seed import seed_all
from sqlalchemy.ext.asyncio import AsyncSession

SVG_NS = "{http://www.w3.org/2000/svg}"
PT_PER_MM = 72.0 / 25.4

WIDTH_MM = 250.0
HEIGHT_MM = 1600.0
GOLD = "#c9a227"
WHITE = "#ffffff"
RED = "#c0392b"

ROBOTO_SHA = "e899ddffc224cb5db4f6c31eb9e3f08adf691a02c0284d2ccad853cce619d138"
AMIRI_SHA = "8f4a9e621ca328439dfe83e25ac9016f7e5b56a497512fd83da14b82f5401747"


@pytest.fixture(scope="module")
def label_font() -> render_fonts.ResolvedFont:
    return render_fonts.resolve_font("Roboto", ROBOTO_SHA)


def _rect(left: float, top: float, width: float, height: float, fill: str) -> ScenePath:
    right, bottom = left + width, top + height
    return ScenePath(
        path_d=f"M{left} {top} L{right} {top} L{right} {bottom} L{left} {bottom} Z",
        fill=fill,
        object_index=0,
        text="",
        area_mm2=width * height,
    )


def _scene(*paths: ScenePath) -> Scene:
    return Scene(width_mm=WIDTH_MM, height_mm=HEIGHT_MM, paths=paths)


def _two_color_scene() -> Scene:
    return _scene(
        _rect(10, 20, 30, 40, GOLD),
        _rect(60, 200, 20, 20, WHITE),
        _rect(100, 400, 15, 15, GOLD),
    )


def _svg_paths(svg: str) -> list[tuple[str, str]]:
    """Every emitted path as (fill, d) — re-parsed from the XML, not from our own data."""
    root = ElementTree.fromstring(svg)
    return [(str(node.get("fill")), str(node.get("d"))) for node in root.findall(f"{SVG_NS}path")]


def _bbox(path_d: str) -> tuple[float, float, float, float]:
    pen = BoundsPen(None)
    parse_path(path_d, pen)
    assert pen.bounds is not None
    return pen.bounds


def _mark_paths(svg: str, color: str) -> list[str]:
    """The four registration marks: the only 12-point closed paths, in emission order."""
    return [d for fill, d in _svg_paths(svg) if fill == color and d.count("L") == 11]


def _design_paths(svg: str) -> list[str]:
    """Everything that is not a registration mark — the customer's geometry.

    (A transformed path comes back through ``SVGPathPen``, which uses ``H``/``V`` shorthand for
    axis-aligned segments, so design paths are identified by *not* being a 12-point mark.)
    """
    return [d for _, d in _svg_paths(svg) if d.count("L") != 11]


def test_each_distinct_colour_gets_its_own_cut_file_in_press_order() -> None:
    files = render_vinyl_cut_files(_two_color_scene(), profile=VinylProfile())

    # One sheet per colour (§6), in the design's stacking order = the order they are pressed.
    assert [f.color for f in files] == [GOLD, WHITE]
    assert [f.layer_index for f in files] == [1, 2]


def test_a_cut_file_contains_only_its_own_colours_paths() -> None:
    files = render_vinyl_cut_files(_two_color_scene(), profile=VinylProfile())

    for cut in files:
        fills = {fill for fill, _ in _svg_paths(cut.svg)}
        assert fills == {cut.color}  # the §6 separation: nothing from another layer leaks in
    # The gold sheet carries both gold shapes plus four marks; white carries one plus four.
    assert len(_svg_paths(files[0].svg)) == 2 + 4
    assert len(_svg_paths(files[1].svg)) == 1 + 4


def test_registration_marks_are_identical_across_every_layer() -> None:
    """The alignment claim: the operator stacks the layers by these, so they must coincide."""
    files = render_vinyl_cut_files(_two_color_scene(), profile=VinylProfile())

    boxes = [[_bbox(d) for d in _mark_paths(cut.svg, cut.color)] for cut in files]
    assert all(len(marks) == 4 for marks in boxes)
    assert boxes[0] == boxes[1]

    # Four corners, each inset from its edges by the configured margin, marks fully on the sheet.
    inset, size = VinylProfile().mark_inset_mm, VinylProfile().mark_size_mm
    corners = {
        (round(box[0], 6), round(box[1], 6), round(box[2], 6), round(box[3], 6)) for box in boxes[0]
    }
    assert corners == {
        (inset, inset, inset + size, inset + size),
        (WIDTH_MM - inset - size, inset, WIDTH_MM - inset, inset + size),
        (inset, HEIGHT_MM - inset - size, inset + size, HEIGHT_MM - inset),
        (WIDTH_MM - inset - size, HEIGHT_MM - inset - size, WIDTH_MM - inset, HEIGHT_MM - inset),
    }


def test_registration_marks_are_closed_outlines_sized_from_the_profile() -> None:
    profile = VinylProfile(mark_size_mm=12.0, mark_inset_mm=8.0)
    cut = render_vinyl_cut_files(_two_color_scene(), profile=profile)[0]

    marks = _mark_paths(cut.svg, cut.color)
    assert len(marks) == 4
    for path_d in marks:
        assert path_d.rstrip().endswith("Z")  # a cutter needs a closed outline, not a stroke
        min_x, min_y, max_x, max_y = _bbox(path_d)
        assert max_x - min_x == pytest.approx(12.0, abs=1e-9)
        assert max_y - min_y == pytest.approx(12.0, abs=1e-9)
    assert min(_bbox(d)[0] for d in marks) == pytest.approx(8.0, abs=1e-9)


def test_cut_files_are_mirrored_for_heat_transfer_vinyl() -> None:
    """HTV is cut in mirror image and pressed face-down; cutting it flat ruins the material."""
    left, width = 10.0, 30.0
    scene = _scene(_rect(left, 20, width, 40, GOLD))

    mirrored = render_vinyl_cut_files(scene, profile=VinylProfile(mirror_cut=True))[0]
    (design,) = _design_paths(mirrored.svg)
    box = _bbox(design)
    assert box[0] == pytest.approx(WIDTH_MM - (left + width), abs=1e-9)
    assert box[2] == pytest.approx(WIDTH_MM - left, abs=1e-9)
    assert (box[1], box[3]) == (20.0, 60.0)  # y is untouched — only X mirrors


def test_mirroring_is_a_setting_and_the_marks_stay_put_either_way() -> None:
    scene = _scene(_rect(10, 20, 30, 40, GOLD))

    flat = render_vinyl_cut_files(scene, profile=VinylProfile(mirror_cut=False))[0]
    (design,) = _design_paths(flat.svg)
    assert _bbox(design)[0] == pytest.approx(10.0, abs=1e-9)  # adhesive vinyl: cut as designed

    mirrored = render_vinyl_cut_files(scene, profile=VinylProfile(mirror_cut=True))[0]
    # The marks are stamped in sheet coordinates, so they are unaffected by the mirror.
    assert [_bbox(d) for d in _mark_paths(flat.svg, GOLD)] == [
        _bbox(d) for d in _mark_paths(mirrored.svg, GOLD)
    ]


def test_no_cut_file_contains_a_live_text_object() -> None:
    """Rule 1 / §6: a cutter cannot interpret text — the glyphs arrive outlined from T5/T6."""
    font = render_fonts.resolve_font("Amiri", AMIRI_SHA)
    scene = build_scene(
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
                }
            ]
        },
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts={"Amiri": font},
    )
    cut = render_vinyl_cut_files(scene, profile=VinylProfile())[0]

    root = ElementTree.fromstring(cut.svg)
    assert root.findall(f".//{SVG_NS}text") == []
    assert root.findall(f".//{SVG_NS}tspan") == []
    assert root.get("width") == "250mm"  # true size on the sheet (§6/§5.4)
    assert len(_svg_paths(cut.svg)) > 4  # the outlines plus the four marks


def test_an_empty_design_produces_no_cut_files(label_font: render_fonts.ResolvedFont) -> None:
    empty = _scene()
    assert render_vinyl_cut_files(empty, profile=VinylProfile()) == ()

    # The guide still renders a valid, correctly-sized page rather than failing.
    pdf = render_weeding_guide_pdf(empty, profile=VinylProfile(), label_font=label_font)
    assert pdf.startswith(b"%PDF")


def test_the_weeding_guide_composites_every_colour_unmirrored(
    label_font: render_fonts.ResolvedFont,
) -> None:
    scene = _two_color_scene()
    guide = weeding_guide_scene(scene, label_font=label_font)

    # The page grows by a legend band; the design keeps its own orientation and position.
    assert guide.width_mm == WIDTH_MM
    assert guide.height_mm > HEIGHT_MM
    design_paths = [path for path in guide.paths if path.object_index != PRODUCTION_CHROME]
    assert [path.path_d for path in design_paths] == [path.path_d for path in scene.paths]
    # Every colour is present, in press order, and each has a legend swatch.
    assert guide.colors()[:2] == (GOLD, WHITE)
    swatches = [
        path
        for path in guide.paths
        if path.object_index == PRODUCTION_CHROME and path.area_mm2 == 100.0
    ]
    assert [path.fill for path in swatches] == [GOLD, WHITE]


def test_the_weeding_guide_pdf_is_true_size_with_a_legend_band(
    label_font: render_fonts.ResolvedFont,
) -> None:
    scene = _two_color_scene()
    expected = weeding_guide_scene(scene, label_font=label_font)
    pdf = render_weeding_guide_pdf(scene, profile=VinylProfile(), label_font=label_font)

    box = PdfReader(io.BytesIO(pdf)).pages[0].mediabox
    assert float(box.width) / PT_PER_MM == pytest.approx(WIDTH_MM, abs=1e-3)
    assert float(box.height) / PT_PER_MM == pytest.approx(expected.height_mm, abs=1e-3)


def test_the_weeding_guides_own_labels_are_outlines_too(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """Rule 1 has no carve-out for the pipeline's own text: the numerals are shaped to outlines."""
    pdf = render_weeding_guide_pdf(
        _two_color_scene(), profile=VinylProfile(), label_font=label_font
    )
    page = PdfReader(io.BytesIO(pdf)).pages[0]
    content = page.get_contents().get_data().decode("latin-1")

    assert "/Font" not in str(page.get("/Resources"))
    assert "Tj" not in content and "TJ" not in content

    # The legend ink and both vinyl colours all reach the sheet.
    colors = set()
    numbers: list[float] = []
    for token in content.split():
        try:
            numbers.append(float(token))
            continue
        except ValueError:
            pass
        if token == "rg" and len(numbers) >= 3:
            colors.add("#" + "".join(f"{round(c * 255):02x}" for c in numbers[-3:]))
        numbers.clear()
    assert {GOLD, WHITE, LEGEND_INK} <= colors


def test_the_guide_can_paint_the_stole_colour_behind_the_design(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """A white layer on a white page is invisible; the backdrop is what makes the guide readable."""
    scene = _scene(_rect(10, 20, 30, 40, WHITE))

    plain = weeding_guide_scene(scene, label_font=label_font)
    assert plain.paths[0].fill == WHITE  # the design itself is first — nothing behind it

    backed = weeding_guide_scene(scene, label_font=label_font, background_hex="#1B2A4A")
    backdrop = backed.paths[0]
    assert backdrop.fill == "#1b2a4a"
    assert _bbox(backdrop.path_d) == (0.0, 0.0, WIDTH_MM, HEIGHT_MM)  # design area only


@pytest.mark.db
async def test_the_seeded_vinyl_profile_loads_and_reflects_edits(db_session: AsyncSession) -> None:
    """Rule 4: the mirror flag and mark geometry are DB rows a shop can change without a deploy."""
    await seed_all(db_session)

    profile = await load_vinyl_profile(db_session)
    assert profile.mirror_cut is True  # heat-transfer vinyl is the shipped assumption
    assert profile.mark_size_mm == 6.0
    assert profile.mark_inset_mm == 5.0

    # A shop switches to adhesive vinyl and a cutter with a bigger mark.
    await db_session.merge(Setting(key=MIRROR_CUT_SETTING, value="false", description=""))
    await db_session.merge(Setting(key=MARK_SIZE_SETTING, value="10", description=""))
    await db_session.flush()

    switched = await load_vinyl_profile(db_session)
    assert switched.mirror_cut is False
    assert switched.mark_size_mm == 10.0


@pytest.mark.db
async def test_a_malformed_vinyl_row_falls_back_to_the_safe_default(
    db_session: AsyncSession,
) -> None:
    """A typo must not flip the mirror silently — that would ruin every sheet cut after it."""
    await seed_all(db_session)
    await db_session.merge(Setting(key=MIRROR_CUT_SETTING, value="maybe", description=""))
    await db_session.merge(Setting(key=MARK_INSET_SETTING, value="", description=""))
    await db_session.flush()

    profile = await load_vinyl_profile(db_session)
    assert profile.mirror_cut is True
    assert profile.mark_inset_mm == 5.0


# --- Clip art (Phase-5 T4) ---------------------------------------------------

# A mark's row geometry as `core.svgclipart` normalises it: mm, bbox top-left at the origin, closed.
MARK_ID = 11
MARK_SIDE_MM = 40.0
MARK_PATH = "M0 0H40V40H0Z"


def test_text_and_a_mark_in_two_colours_emit_two_correct_cut_files() -> None:
    """The T4 acceptance case, read back out of the artefacts (§6, §14).

    A real shaped text object in one vinyl colour and a clip-art mark in another: two sheets, each
    carrying only its own colour's geometry at the millimetre coordinates it was placed at, and
    neither carrying a live text object for a cutter to fail on (Rule 1).
    """
    font = render_fonts.resolve_font("Amiri", AMIRI_SHA)
    canvas = {
        "objects": [
            {
                "type": "Textbox",
                "text": "مبروك",
                "fontFamily": "Amiri",
                "fontSize": 30,
                "fill": WHITE,
                "left": 20,
                "top": 100,
                "width": 150,
                "direction": "rtl",
            },
            {
                "type": "Path",
                "clipArtId": MARK_ID,
                "fill": GOLD,
                "left": 60,
                "top": 300,
                "scaleX": 1,
                "scaleY": 1,
            },
        ]
    }
    scene = build_scene(
        canvas,
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts={"Amiri": font},
        clip_art={MARK_ID: MARK_PATH},
    )

    files = render_vinyl_cut_files(scene, profile=VinylProfile(mirror_cut=False))
    assert [f.color for f in files] == [WHITE, GOLD]  # stacking order = press order

    for cut in files:
        root = ElementTree.fromstring(cut.svg)
        assert root.findall(f".//{SVG_NS}text") == []  # Rule 1, in both output files
        assert {fill for fill, _ in _svg_paths(cut.svg)} == {cut.color}  # no colour leaks across
        assert root.get("width") == "250mm"  # true size on the sheet

    # The gold sheet carries exactly the mark (plus the four registration marks), at its placed
    # position and size — the §6 claim asserted by re-parsing the emitted vector, never by eye.
    (mark_d,) = _design_paths(files[1].svg)
    min_x, min_y, max_x, max_y = _bbox(mark_d)
    assert (min_x, min_y) == pytest.approx((60.0, 300.0), abs=0.05)
    assert (max_x - min_x, max_y - min_y) == pytest.approx((MARK_SIDE_MM, MARK_SIDE_MM), abs=0.05)

    # The white sheet carries the shaped Arabic and nothing of the mark.
    white_paths = _design_paths(files[0].svg)
    assert white_paths and all(_bbox(d)[1] < 300.0 for d in white_paths)


# --- Text stroke (Phase-5 T6) -------------------------------------------------


def _stroked_scene(*, stroke_width: float = 6.0) -> Scene:
    """A single stroked letter: white fill, gold border, placed at a known millimetre position."""
    font = render_fonts.resolve_font("Roboto", ROBOTO_SHA)
    canvas = {
        "objects": [
            {
                "type": "Textbox",
                "text": "Grad",
                "fontFamily": "Roboto",
                "fontSize": 40,
                "fill": WHITE,
                "stroke": GOLD,
                "strokeWidth": stroke_width,
                "left": 30,
                "top": 200,
                "width": 180,
                "direction": "ltr",
            }
        ]
    }
    return build_scene(
        canvas, width_mm=WIDTH_MM, height_mm=HEIGHT_MM, fonts={"Roboto": font}, clip_art={}
    )


def test_a_stroked_letter_cuts_as_two_layers_in_press_order() -> None:
    """The T6 acceptance case (§5.7, Q6): a stroked letter is **two cut files**, not one.

    The stroke sheet is pressed first and the fill sheet lands on top, so only the border shows
    — which is why the stroke layer comes first and why the design costs one extra press pass.
    """
    files = render_vinyl_cut_files(_stroked_scene(), profile=VinylProfile(mirror_cut=False))

    assert [f.color for f in files] == [GOLD, WHITE]  # stroke sheet first, fill over it
    assert [f.layer_index for f in files] == [1, 2]
    for cut in files:
        assert {fill for fill, _ in _svg_paths(cut.svg)} == {cut.color}  # no colour leaks across


def test_neither_stroke_sheet_contains_a_stroke_attribute_or_live_text() -> None:
    """§6: "a cutter cannot interpret text objects" — and it cannot interpret a `stroke` attribute
    either. The border must arrive as closed filled geometry on both sheets (Rule 1)."""
    files = render_vinyl_cut_files(_stroked_scene(), profile=VinylProfile(mirror_cut=False))

    for cut in files:
        root = ElementTree.fromstring(cut.svg)
        assert root.findall(f".//{SVG_NS}text") == []
        assert root.findall(f".//{SVG_NS}tspan") == []
        assert "<text" not in cut.svg
        assert "stroke=" not in cut.svg  # geometry only — no stroke attribute anywhere
        for path_d in _design_paths(cut.svg):
            assert path_d.rstrip().endswith("Z")  # closed contours a plotter can follow


def test_the_stroke_sheet_re_parses_to_the_fill_sheet_grown_by_the_half_width() -> None:
    """The geometric claim, read back out of both artefacts: the border sits 3 mm outside the glyph
    on every side for a 6 mm stroke (Fabric centres a stroke on the outline)."""
    files = render_vinyl_cut_files(
        _stroked_scene(stroke_width=6.0), profile=VinylProfile(mirror_cut=False)
    )
    stroke_sheet, fill_sheet = files

    stroke_box = _bbox(" ".join(_design_paths(stroke_sheet.svg)))
    fill_box = _bbox(" ".join(_design_paths(fill_sheet.svg)))

    assert stroke_box[0] == pytest.approx(fill_box[0] - 3.0, abs=0.1)
    assert stroke_box[1] == pytest.approx(fill_box[1] - 3.0, abs=0.1)
    assert stroke_box[2] == pytest.approx(fill_box[2] + 3.0, abs=0.1)
    assert stroke_box[3] == pytest.approx(fill_box[3] + 3.0, abs=0.1)


def test_both_layers_mirror_together_for_heat_transfer() -> None:
    """HTV is cut face-down, so both sheets flip — and they must flip *by the same amount*, or the
    border no longer lines up with its glyph when the operator stacks them."""
    unmirrored = render_vinyl_cut_files(_stroked_scene(), profile=VinylProfile(mirror_cut=False))
    mirrored = render_vinyl_cut_files(_stroked_scene(), profile=VinylProfile(mirror_cut=True))

    for plain, flipped in zip(unmirrored, mirrored, strict=True):
        plain_box = _bbox(" ".join(_design_paths(plain.svg)))
        flipped_box = _bbox(" ".join(_design_paths(flipped.svg)))
        # x mirrors about the sheet width; y is untouched.
        assert flipped_box[0] == pytest.approx(WIDTH_MM - plain_box[2], abs=0.05)
        assert flipped_box[2] == pytest.approx(WIDTH_MM - plain_box[0], abs=0.05)
        assert (flipped_box[1], flipped_box[3]) == pytest.approx(
            (plain_box[1], plain_box[3]), abs=0.05
        )

    # The registration marks stay put either way, so the stacked layers still align.
    assert [_bbox(d) for d in _mark_paths(unmirrored[0].svg, GOLD)] == [
        _bbox(d) for d in _mark_paths(mirrored[0].svg, GOLD)
    ]


def test_a_stroke_in_the_fill_colour_stays_one_sheet() -> None:
    """A border in the same colour as the fill is one vinyl colour, so it is one cut file and one
    press pass — the separation follows the colours, not the number of objects."""
    font = render_fonts.resolve_font("Roboto", ROBOTO_SHA)
    scene = build_scene(
        {
            "objects": [
                {
                    "type": "Textbox",
                    "text": "Grad",
                    "fontFamily": "Roboto",
                    "fontSize": 40,
                    "fill": WHITE,
                    "stroke": WHITE,
                    "strokeWidth": 4,
                    "left": 30,
                    "top": 200,
                    "width": 180,
                    "direction": "ltr",
                }
            ]
        },
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts={"Roboto": font},
        clip_art={},
    )

    files = render_vinyl_cut_files(scene, profile=VinylProfile(mirror_cut=False))
    assert [f.color for f in files] == [WHITE]


# --- §5.7: a raster never reaches a vinyl artefact (Phase-5 T10) ---------------------------


def _scene_with_a_raster() -> Scene:
    """A vinyl scene that has somehow acquired a customer image — the state under test."""
    return Scene(
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        paths=(_rect(10, 20, 30, 40, GOLD),),
        images=(
            SceneImage(
                source=ImageSource(mime="image/png", data=b"\x89PNG\r\n\x1a\n"),
                asset_id=uuid.uuid4(),
                width_mm=50.0,
                height_mm=25.0,
                transform=Transform().translate(10.0, 100.0),
                object_index=1,
            ),
        ),
    )


def test_a_colour_subset_can_never_carry_a_raster(label_font: render_fonts.ResolvedFont) -> None:
    """The structural half: a cut file is separated by fill, and a raster has none.

    This is why the two kinds of content live in separate tuples on ``Scene`` — the separation that
    produces a cut file is *incapable* of putting a bitmap in one, rather than merely not doing so.
    """
    assert _scene_with_a_raster().subset_by_color(GOLD).images == ()


def test_vinyl_output_refuses_a_design_carrying_a_raster(
    label_font: render_fonts.ResolvedFont,
) -> None:
    """The loud half. §5.7 permits a customer image for **sublimation only**.

    The validator refuses vinyl + image at quote, save, cart-add and checkout, so reaching here
    means something upstream is wrong. Raising is still right: the alternative is a cut set and a
    weeding guide that quietly omit part of the design, which the operator discovers only after
    pressing the stole.
    """
    scene = _scene_with_a_raster()
    with pytest.raises(SceneError, match="sublimation only"):
        render_vinyl_cut_files(scene, profile=VinylProfile())
    with pytest.raises(SceneError, match="sublimation only"):
        weeding_guide_scene(scene, label_font=label_font)

    # The same scene without the raster renders normally, so the guard is what fired.
    assert render_vinyl_cut_files(_two_color_scene(), profile=VinylProfile())
