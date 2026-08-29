"""Sublimation transfer PDF (SPEC §6, Phase-4 T7).

The §14-non-negotiable coverage for the first output family: every geometric and colour claim is
asserted by **re-parsing the emitted PDF** — its media box and its content-stream operators — never
by eye. Getting the size or the mirror wrong wastes a stole and a sheet of transfer paper per unit,
and a live text object in a production artefact violates Rule 1 / §6, so both are checked directly.
"""

from __future__ import annotations

import io
import json
import uuid

import cairosvg
import pytest
from app.models.setting import Setting
from app.services.render import fonts as render_fonts
from app.services.render.scene import ImageSource, Scene, ScenePath, build_scene
from app.services.render.sublimation import (
    BLEED_MM_SETTING,
    CORRECTION_PREFIX,
    CORRECTION_SWATCHES_SETTING,
    ColorCorrection,
    SublimationProfile,
    load_sublimation_profile,
    render_sublimation_pdf,
    sublimation_scene,
)
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path
from PIL import Image
from pypdf import PdfReader
from scripts.seed import seed_all
from sqlalchemy.ext.asyncio import AsyncSession

WIDTH_MM = 250.0
HEIGHT_MM = 1600.0
BLEED_MM = 3.0
GOLD = "#c9a227"

PT_PER_MM = 72.0 / 25.4

# The seeded Amiri hash (T4) — the one real shaped scene, for the Rule-1 claim.
AMIRI_SHA = "8f4a9e621ca328439dfe83e25ac9016f7e5b56a497512fd83da14b82f5401747"


def _scene(*paths: ScenePath, width_mm: float = WIDTH_MM, height_mm: float = HEIGHT_MM) -> Scene:
    return Scene(width_mm=width_mm, height_mm=height_mm, paths=paths)


def _rect(left: float, top: float, width: float, height: float, fill: str = GOLD) -> ScenePath:
    """A synthetic closed path — exact coordinates make the mirror assertion unambiguous."""
    right, bottom = left + width, top + height
    return ScenePath(
        path_d=f"M{left} {top} L{right} {top} L{right} {bottom} L{left} {bottom} Z",
        fill=fill,
        object_index=0,
        text="",
        area_mm2=width * height,
    )


def _page(pdf: bytes):
    return PdfReader(io.BytesIO(pdf)).pages[0]


def _content(pdf: bytes) -> str:
    return _page(pdf).get_contents().get_data().decode("latin-1")


def _media_box_mm(pdf: bytes) -> tuple[float, float]:
    box = _page(pdf).mediabox
    return float(box.width) / PT_PER_MM, float(box.height) / PT_PER_MM


def _path_points_mm(pdf: bytes) -> list[tuple[float, float]]:
    """Every path point in the content stream, in mm.

    cairo opens the page with ``1 0 0 -1 0 <height> cm``, so the coordinates that follow are already
    in a top-left-origin, y-down space — the same space the scene uses — and only need pt → mm.
    """
    points: list[tuple[float, float]] = []
    numbers: list[float] = []
    for token in _content(pdf).split():
        try:
            numbers.append(float(token))
            continue
        except ValueError:
            pass
        if token == "re" and len(numbers) >= 4:
            # cairo collapses an axis-aligned rectangle to `x y w h re`; expand to its corners.
            x, y, width, height = numbers[-4:]
            operands = [x, y, x + width, y, x + width, y + height, x, y + height]
        elif token in ("m", "l", "c"):
            operands = numbers[-2 * (3 if token == "c" else 1) :]
        else:
            numbers.clear()
            continue
        points.extend(
            (operands[i] / PT_PER_MM, operands[i + 1] / PT_PER_MM)
            for i in range(0, len(operands), 2)
        )
        numbers.clear()
    return points


def _fill_colors(pdf: bytes) -> list[str]:
    """Every non-stroking colour set in the content stream, as hex."""
    colors: list[str] = []
    numbers: list[float] = []
    for token in _content(pdf).split():
        try:
            numbers.append(float(token))
            continue
        except ValueError:
            pass
        if token == "rg" and len(numbers) >= 3:
            colors.append("#" + "".join(f"{round(c * 255):02x}" for c in numbers[-3:]))
        numbers.clear()
    return colors


def test_media_box_is_true_physical_size_plus_bleed() -> None:
    pdf = render_sublimation_pdf(_scene(_rect(10, 20, 30, 40)), profile=SublimationProfile())

    width_mm, height_mm = _media_box_mm(pdf)
    # True size (§5.4) with the §6 bleed on all four edges — the press prints this at 100%.
    assert width_mm == pytest.approx(WIDTH_MM + 2 * BLEED_MM, abs=1e-3)
    assert height_mm == pytest.approx(HEIGHT_MM + 2 * BLEED_MM, abs=1e-3)
    assert pdf.startswith(b"%PDF")


def test_the_scene_is_mirrored_on_x_and_only_on_x() -> None:
    """Transfer paper is pressed face-down (§6): reversed on X, never flipped top-to-bottom."""
    left, top, width, height = 10.0, 20.0, 30.0, 40.0
    scene = _scene(_rect(left, top, width, height))
    pdf = render_sublimation_pdf(scene, profile=SublimationProfile())

    xs = [x for x, _ in _path_points_mm(pdf)]
    ys = [y for _, y in _path_points_mm(pdf)]
    # x → bleed + (width - x): the rect's left edge becomes its right edge on the sheet.
    assert min(xs) == pytest.approx(BLEED_MM + WIDTH_MM - (left + width), abs=1e-3)
    assert max(xs) == pytest.approx(BLEED_MM + WIDTH_MM - left, abs=1e-3)
    # y is only offset by the bleed — a design at the top of the stole stays at the top.
    assert min(ys) == pytest.approx(BLEED_MM + top, abs=1e-3)
    assert max(ys) == pytest.approx(BLEED_MM + top + height, abs=1e-3)


def test_no_text_object_and_no_embedded_font_reach_the_artefact() -> None:
    """Rule 1 / §6 'Both': the glyphs arrive outlined from T5/T6; nothing live is emitted."""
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
                    "textAlign": "right",
                }
            ]
        },
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts={"Amiri": font},
    )
    pdf = render_sublimation_pdf(scene, profile=SublimationProfile())

    content = _content(pdf)
    assert " BT" not in content and content.split()[0] != "BT"  # no text object begins
    assert "Tj" not in content and "TJ" not in content  # nothing is shown as text
    assert "/Font" not in str(_page(pdf).get("/Resources"))  # no font is embedded
    assert _path_points_mm(pdf), "the Arabic outlines are present as vector path geometry"


def test_a_correction_setting_shifts_the_printed_colour() -> None:
    scene = _scene(_rect(10, 20, 30, 40, fill=GOLD))

    identity = _fill_colors(render_sublimation_pdf(scene, profile=SublimationProfile()))
    assert identity == [GOLD]  # uncalibrated: the design's colour, unchanged

    swatched = _fill_colors(
        render_sublimation_pdf(
            scene,
            profile=SublimationProfile(correction=ColorCorrection(swatches={GOLD: "#b8930f"})),
        )
    )
    assert swatched == ["#b8930f"]  # the shop's measured value for this exact colour

    curved = _fill_colors(
        render_sublimation_pdf(
            scene,
            profile=SublimationProfile(correction=ColorCorrection(offsets=(0.0, 0.0, -20.0))),
        )
    )
    assert curved == ["#c9a213"]  # blue channel pulled down 20: 0x27 → 0x13


def test_color_correction_layers_swatches_over_the_channel_curve() -> None:
    correction = ColorCorrection(
        swatches={GOLD: "#b8930f"}, gains=(1.0, 1.0, 0.5), offsets=(0.0, 0.0, 0.0)
    )
    # A measured swatch wins outright — the curve never touches it.
    assert correction.apply(GOLD) == "#b8930f"
    assert correction.apply(GOLD.upper()) == "#b8930f"
    # Anything unmeasured runs through the curve.
    assert correction.apply("#ffffff") == "#ffff80"

    # Results clamp into range rather than wrapping or raising.
    assert ColorCorrection(offsets=(300.0, 0.0, 0.0)).apply("#808080") == "#ff8080"
    assert ColorCorrection(gains=(-5.0, 1.0, 1.0)).apply("#808080") == "#008080"

    # Identity is the shipped state, and unparseable input is passed through untouched.
    assert ColorCorrection().is_identity
    assert not correction.is_identity
    assert ColorCorrection().apply("#c9a227") == GOLD
    assert ColorCorrection().apply("rgb(1,2,3)") == "rgb(1,2,3)"


def test_bleed_is_a_profile_value_not_a_constant() -> None:
    scene = _scene(_rect(10, 20, 30, 40))
    pdf = render_sublimation_pdf(scene, profile=SublimationProfile(bleed_mm=10.0))

    width_mm, height_mm = _media_box_mm(pdf)
    assert width_mm == pytest.approx(WIDTH_MM + 20.0, abs=1e-3)
    assert height_mm == pytest.approx(HEIGHT_MM + 20.0, abs=1e-3)
    left_edge = min(x for x, _ in _path_points_mm(pdf))
    assert left_edge == pytest.approx(10.0 + WIDTH_MM - 40.0, abs=1e-3)


def test_the_mirrored_scene_keeps_true_size_and_stacking_order() -> None:
    scene = _scene(_rect(0, 0, 10, 10, fill=GOLD), _rect(50, 50, 10, 10, fill="#ffffff"))
    imaged = sublimation_scene(scene, profile=SublimationProfile())

    assert imaged.width_mm == WIDTH_MM + 2 * BLEED_MM
    assert imaged.height_mm == HEIGHT_MM + 2 * BLEED_MM
    assert len(imaged.paths) == 2
    assert imaged.colors() == (GOLD, "#ffffff")  # order preserved, so layering is unchanged


def test_an_empty_design_still_renders_a_correctly_sized_page() -> None:
    pdf = render_sublimation_pdf(_scene(), profile=SublimationProfile())

    width_mm, height_mm = _media_box_mm(pdf)
    assert width_mm == pytest.approx(WIDTH_MM + 2 * BLEED_MM, abs=1e-3)
    assert height_mm == pytest.approx(HEIGHT_MM + 2 * BLEED_MM, abs=1e-3)
    assert _path_points_mm(pdf) == []


@pytest.mark.db
async def test_seeded_profile_is_identity_and_reflects_calibration(
    db_session: AsyncSession,
) -> None:
    """Rule 4: the bleed and the correction table are DB rows, and the seed ships them identity."""
    await seed_all(db_session)

    profile = await load_sublimation_profile(db_session)
    assert profile.bleed_mm == BLEED_MM  # §6's 3 mm, from the Setting row
    assert profile.correction.is_identity  # uncalibrated until a test print says otherwise

    # A shop calibrates: one measured swatch + a blue-channel curve, no deploy involved.
    await db_session.merge(
        Setting(
            key=CORRECTION_SWATCHES_SETTING,
            value=json.dumps({GOLD: "#b8930f"}),
            description="",
        )
    )
    await db_session.merge(Setting(key=f"{CORRECTION_PREFIX}.b_gain", value="0.5", description=""))
    await db_session.merge(Setting(key=BLEED_MM_SETTING, value="5", description=""))
    await db_session.flush()

    calibrated = await load_sublimation_profile(db_session)
    assert calibrated.bleed_mm == 5.0
    assert not calibrated.correction.is_identity
    assert calibrated.correction.apply(GOLD) == "#b8930f"
    assert calibrated.correction.apply("#ffffff") == "#ffff80"


@pytest.mark.db
async def test_a_malformed_calibration_row_falls_back_to_identity(
    db_session: AsyncSession,
) -> None:
    """A typo must not take production down — nor may it silently skew the printed colour."""
    await seed_all(db_session)
    await db_session.merge(
        Setting(key=CORRECTION_SWATCHES_SETTING, value="not json", description="")
    )
    await db_session.merge(Setting(key=f"{CORRECTION_PREFIX}.r_gain", value="abc", description=""))
    await db_session.merge(Setting(key=BLEED_MM_SETTING, value="", description=""))
    await db_session.flush()

    profile = await load_sublimation_profile(db_session)
    assert profile.bleed_mm == BLEED_MM
    assert profile.correction.is_identity


# --- Clip art (Phase-5 T4) ---------------------------------------------------

MARK_ID = 11
MARK_SIDE_MM = 40.0
MARK_PATH = "M0 0H40V40H0Z"


def test_the_transfer_mirrors_a_mark_together_with_the_text() -> None:
    """§6: the whole design is mirrored as one, so a mark and the text keep their relationship.

    Mirroring the objects independently would print a transfer whose mark sits on the wrong side of
    the text — the design would be readable and still wrong. Asserted by reading both back out of
    the PDF and checking they reflect about the same axis.
    """
    font = render_fonts.resolve_font("Amiri", AMIRI_SHA)
    canvas = {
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
            },
            {
                "type": "Path",
                "clipArtId": MARK_ID,
                "fill": GOLD,
                "left": 180,
                "top": 400,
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
    profile = SublimationProfile(bleed_mm=BLEED_MM)

    # The mark's own x-extent, isolated by its y band (400 mm down, far below the text).
    def mark_x_range(pdf: bytes) -> tuple[float, float]:
        xs = [x for x, y in _path_points_mm(pdf) if y > 300.0]
        assert xs, "the mark's geometry is missing from the transfer"
        return min(xs), max(xs)

    def text_x_range(pdf: bytes) -> tuple[float, float]:
        xs = [x for x, y in _path_points_mm(pdf) if y < 300.0]
        assert xs, "the text's geometry is missing from the transfer"
        return min(xs), max(xs)

    pdf = render_sublimation_pdf(scene, profile=profile)
    mark_min, mark_max = mark_x_range(pdf)
    text_min, text_max = text_x_range(pdf)

    # Mirrored about the page's centre: x -> page_width - x, with the bleed inset applied to both.
    page_width = WIDTH_MM + 2 * BLEED_MM
    assert mark_min == pytest.approx(page_width - (BLEED_MM + 180 + MARK_SIDE_MM), abs=0.05)
    assert mark_max == pytest.approx(page_width - (BLEED_MM + 180), abs=0.05)
    # The same reflection axis for both objects — one mirror over the whole design.
    assert (mark_min + mark_max) / 2 + (BLEED_MM + 180 + MARK_SIDE_MM / 2) == pytest.approx(
        (text_min + text_max) / 2 + _unmirrored_text_centre(scene), abs=0.05
    )


def _unmirrored_text_centre(scene) -> float:
    """The text object's centre x in the scene, before mirroring (its path is path 0)."""
    pen = BoundsPen(None)
    parse_path(scene.paths[0].path_d, pen)
    min_x, _, max_x, _ = pen.bounds
    return BLEED_MM + (min_x + max_x) / 2


# --- Curved text on the transfer (SPEC §5.7, §6, Phase-5 T8) ---------------------------------

ROBOTO_SHA = "e899ddffc224cb5db4f6c31eb9e3f08adf691a02c0284d2ccad853cce619d138"


def test_a_curved_design_reaches_the_transfer_as_outlines_only() -> None:
    """Rule 1 / §6 on the §5.7 arc: the curve is geometry on the sheet, never text on a path.

    The one place the pipeline could have taken the easy road — emitting the arc and letting a
    consumer ride text along it — and the one a press cannot follow. Asserted on the artefact that
    actually prints, by reading the content stream back.
    """
    font = render_fonts.resolve_font("Roboto", ROBOTO_SHA)

    def transfer(**extra: object) -> bytes:
        obj = {
            "type": "Textbox",
            "text": "Class of 2026",
            "fontFamily": "Roboto",
            "fontSize": 24,
            "fill": GOLD,
            "left": 20,
            "top": 100,
            "width": 200,
            "direction": "ltr",
            "textAlign": "center",
        }
        obj.update(extra)
        scene = build_scene(
            {"objects": [obj]},
            width_mm=WIDTH_MM,
            height_mm=HEIGHT_MM,
            fonts={"Roboto": font},
        )
        return render_sublimation_pdf(scene, profile=SublimationProfile(bleed_mm=BLEED_MM))

    pdf = transfer(curvature=65)

    content = _content(pdf)
    assert " BT" not in content and content.split()[0] != "BT"  # no text object begins
    assert "Tj" not in content and "TJ" not in content  # nothing is shown as text
    assert "/Font" not in str(_page(pdf).get("/Resources"))  # no font is embedded
    points = _path_points_mm(pdf)
    assert points, "the curved outlines are missing from the transfer"

    # And the arc really is on the sheet, not quietly flattened: the same string rises and falls
    # with the curve, so its ink is far taller than the flat line's.
    def ink_height(pdf_bytes: bytes) -> float:
        ys = [y for _, y in _path_points_mm(pdf_bytes)]
        return max(ys) - min(ys)

    assert ink_height(pdf) > ink_height(transfer()) * 2


# --- §5.7 customer images on the transfer (Phase-5 T10) ------------------------------------
#
# A raster cannot have its coordinates rewritten the way a path can, so the two §6 properties that
# matter most for it — true size and the mirror — are asserted by rasterising the transfer and
# reading pixels back, not by inspecting the transform we ourselves wrote.

_IMG_ASSET = uuid.UUID("b0000000-0000-4000-8000-00000000000a")
_IMG_PX = (120, 60)
_IMG_MM = (60.0, 30.0)
_IMG_LEFT_MM, _IMG_TOP_MM = 20.0, 40.0
_LEFT_HALF, _RIGHT_HALF = (220, 40, 40), (40, 60, 220)


def _two_tone_png() -> bytes:
    """A PNG whose left half and right half differ — so a mirror is visible in the pixels."""
    image = Image.new("RGB", _IMG_PX, _LEFT_HALF)
    for x in range(_IMG_PX[0] // 2, _IMG_PX[0]):
        for y in range(_IMG_PX[1]):
            image.putpixel((x, y), _RIGHT_HALF)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _image_scene(data: bytes | None = None) -> Scene:
    """A one-image design at a known place on a small page, so pixel maths stays readable."""
    return build_scene(
        {
            "objects": [
                {
                    "type": "Image",
                    "assetId": str(_IMG_ASSET),
                    "left": _IMG_LEFT_MM,
                    "top": _IMG_TOP_MM,
                    "width": _IMG_PX[0],
                    "height": _IMG_PX[1],
                    "scaleX": _IMG_MM[0] / _IMG_PX[0],
                    "scaleY": _IMG_MM[1] / _IMG_PX[1],
                }
            ]
        },
        width_mm=200.0,
        height_mm=100.0,
        fonts={},
        images={_IMG_ASSET: ImageSource(mime="image/png", data=data or _two_tone_png())},
    )


def _raster(scene: Scene) -> tuple[Image.Image, float]:
    """Rasterise the scene's SVG and return it with its pixels-per-mm.

    The factor is derived from the produced bitmap rather than assumed: cairosvg sizes a
    millimetre-dimensioned SVG through its own DPI, and hard-coding that would make the pixel
    assertions below depend on a library default rather than on the geometry under test.
    """
    png = cairosvg.svg2png(bytestring=scene.to_svg().encode("utf-8"))
    image = Image.open(io.BytesIO(png)).convert("RGB")
    return image, image.width / scene.width_mm


def test_the_transfer_carries_the_raster_mirrored_at_true_size() -> None:
    """§6's two non-negotiables for a customer image: true physical size, and mirrored on X.

    A transfer is pressed face-down, so the sheet must be the reverse of the finished stole. This is
    read back out of the rendered pixels rather than off the matrix, because the matrix is the thing
    under test: composing the mirror onto a raster's placement is the step that could silently do
    nothing (or flip it twice) and still look plausible in the code.
    """
    profile = SublimationProfile(bleed_mm=BLEED_MM)
    mirrored = sublimation_scene(_image_scene(), profile=profile)

    # True size, on the bleed-expanded page: the mirror maps x → bleed + width − x, so the image's
    # left edge lands the same distance in from the *right* edge that it started from the left.
    placed = mirrored.images[0]
    assert placed.placed_width_mm == pytest.approx(_IMG_MM[0])
    assert placed.placed_height_mm == pytest.approx(_IMG_MM[1])
    minimum_x, minimum_y, maximum_x, maximum_y = placed.bounds()
    assert minimum_x == pytest.approx(BLEED_MM + 200.0 - _IMG_LEFT_MM - _IMG_MM[0])
    assert maximum_x == pytest.approx(BLEED_MM + 200.0 - _IMG_LEFT_MM)
    assert minimum_y == pytest.approx(BLEED_MM + _IMG_TOP_MM)
    assert maximum_y == pytest.approx(BLEED_MM + _IMG_TOP_MM + _IMG_MM[1])

    # And the pixels really are reversed: the source's left half is its right half on the sheet.
    sheet, per_mm = _raster(mirrored)
    row = int((BLEED_MM + _IMG_TOP_MM + _IMG_MM[1] / 2) * per_mm)
    assert sheet.getpixel((int((minimum_x + _IMG_MM[0] * 0.25) * per_mm), row)) == _RIGHT_HALF
    assert sheet.getpixel((int((minimum_x + _IMG_MM[0] * 0.75) * per_mm), row)) == _LEFT_HALF

    # Unmirrored, the same two samples read the other way round — so the assertion above is the
    # mirror doing work and not an accident of how the fixture was built.
    original, per_mm = _raster(_image_scene())
    row = int((_IMG_TOP_MM + _IMG_MM[1] / 2) * per_mm)
    assert original.getpixel((int((_IMG_LEFT_MM + _IMG_MM[0] * 0.25) * per_mm), row)) == _LEFT_HALF
    assert original.getpixel((int((_IMG_LEFT_MM + _IMG_MM[0] * 0.75) * per_mm), row)) == _RIGHT_HALF


def test_the_transfer_pdf_embeds_the_raster() -> None:
    """The whole pipeline end to end: a design with an image renders to a PDF at the right size."""
    profile = SublimationProfile(bleed_mm=BLEED_MM)
    pdf = render_sublimation_pdf(_image_scene(), profile=profile)
    page = PdfReader(io.BytesIO(pdf)).pages[0]

    assert float(page.mediabox.width) == pytest.approx((200.0 + 2 * BLEED_MM) * PT_PER_MM, abs=1.0)
    assert float(page.mediabox.height) == pytest.approx((100.0 + 2 * BLEED_MM) * PT_PER_MM, abs=1.0)
    # cairosvg writes an embedded raster as an XObject image resource; a PDF with the image dropped
    # would carry none, which is the silent failure worth catching.
    resources = page["/Resources"].get_object()
    xobjects = resources.get("/XObject", {}).get_object()
    kinds = {obj.get_object()["/Subtype"] for obj in xobjects.values()}
    assert "/Image" in kinds


def test_an_identity_table_never_decodes_the_raster() -> None:
    """The shipped state costs nothing: identity returns the very same object, bytes untouched.

    Worth asserting rather than assuming — this is what keeps a decompression bomb out of the
    ordinary render path entirely. Only a shop that has actually calibrated reaches the decoder.
    """
    source = ImageSource(mime="image/png", data=_two_tone_png())
    assert ColorCorrection().apply_raster(source) is source


def test_a_calibrated_curve_corrects_the_raster_too() -> None:
    """§6: printed output must track the preview — for a photograph as much as for a fill.

    Without this a calibrated shop would press corrected text beside an uncorrected photograph on
    the same sheet, and nothing in the artefact would say so.
    """
    halved = ColorCorrection(gains=(0.5, 0.5, 0.5))
    corrected = halved.apply_raster(ImageSource(mime="image/png", data=_two_tone_png()))

    assert corrected.data != _two_tone_png()
    pixels = Image.open(io.BytesIO(corrected.data)).convert("RGB")
    assert pixels.getpixel((0, 0)) == tuple(round(c * 0.5) for c in _LEFT_HALF)
    # The same curve the fills get — asserted against the fill path, so the two cannot drift.
    assert halved.apply("#dc2828") == "#6e1414"


def test_the_measured_swatch_map_does_not_repaint_a_photograph() -> None:
    """Swatches map *design colours* a shop measured; a raster has none (documented limit).

    A swatch substitution applied per pixel would repaint parts of an image the shop never measured.
    The curve is the layer that covers the rest of the colour space, and a raster is exactly that —
    so a swatches-only table leaves the pixels alone while still recolouring the fills.
    """
    swatch_only = ColorCorrection(swatches={"#dc2828": "#000000"})
    source = ImageSource(mime="image/png", data=_two_tone_png())
    # Compared as pixels, not bytes: a swatches-only table is not the identity table, so it still
    # runs the (unit) curve and re-encodes. What must not change is the image itself.
    corrected = Image.open(io.BytesIO(swatch_only.apply_raster(source).data)).convert("RGB")
    original = Image.open(io.BytesIO(source.data)).convert("RGB")
    assert corrected.tobytes() == original.tobytes()
    assert swatch_only.apply("#dc2828") == "#000000"
