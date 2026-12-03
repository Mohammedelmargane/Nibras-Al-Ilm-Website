"""Design validator — the Rule-3 server authority (SPEC §13.1, §5.8, §5.1, §14 — non-negotiable).

Exercises ``services.design_validation.validate_design`` against ``nibras_test`` (rolled back per
test): the §13.1 re-validation (stole active, method allowed, fonts real, colours in stock, colour
cap, print-area bounds) and the §5.8 Arabic structural rejections. Each failing case asserts its
*specific* machine code (never a silent correction); the happy paths assert the ``ValidatedDesign``
pricing snapshot the PricingService consumes.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import pytest
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.configurator import (
    ClipArt,
    DesignFont,
    PrintMethod,
    StoleBase,
    StoleStyle,
    VinylColor,
    VinylFinish,
)
from app.models.setting import Setting
from app.services import assets as asset_service
from app.services import design_validation as dv
from app.services.render import fonts as render_fonts
from app.services.render.shaping import text_extent
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, three_place_style, uniform_style

pytestmark = pytest.mark.db

# The seeded Cairo binary's sha256 (assets/fonts/cairo.woff2) — the validator resolves and
# hash-verifies the real font to measure text exactly (§13.1, §5.8-6).
CAIRO_SHA256 = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"


@dataclass
class ValidationSeed:
    dark_stole_id: int  # allowed_methods = ["vinyl"] only
    normal_stole_id: int  # ["sublimation", "vinyl"]
    inactive_stole_id: int
    two_panel_stole_id: int  # STANDARD — two side panels
    three_place_stole_id: int  # STANDARD plus the 450 x 450 back panel
    white_price: int
    black_price: int
    mark_id: int  # an active ClipArt row
    retired_mark_id: int  # the same artwork, deactivated


# A clip-art mark as `core.svgclipart` normalises one: millimetres, bounding box top-left at the
# origin, closed contour. A 100 mm square makes every geometric assertion below exact.
_MARK_PATH = "M0 0H100V100H0Z"
_MARK_SIDE_MM = 100.0

# §5.7 customer image fixtures (Phase-5 T10). 1200 px across 100 mm is 304.8 DPI — comfortably
# above the 300 warn level; the *same file* across 235 mm is 129.7, below the 150 floor. That one
# pair is the whole rule: the file never changes, the placement does. 235 rather than a rounder
# number so the blown-up placement still fits the 250 mm platen and the DPI rule is what fails.
_ASSET_ID = uuid.UUID("a0000000-0000-4000-8000-000000000001")
_OTHER_ASSET_ID = uuid.UUID("a0000000-0000-4000-8000-000000000002")
_SESSION_ID = "guest-session-under-test"
_OTHER_SESSION_ID = "some-other-customers-session"
_IMAGE_PX = (1200, 800)
_SHARP_MM = 100.0
_BLURRY_MM = 235.0

# The seeded two-panel stole's gap: panel 0 is x ∈ [0, 250], panel 1 is x ∈ [290, 540].
_PANEL_GAP_MM = 40
_SECOND_PANEL_LEFT_MM = 250 + _PANEL_GAP_MM


# Five in-stock vinyl colours + one out of stock (the §5.1 greyed swatch).
_WHITE, _BLACK, _GOLD, _RED, _BLUE = "#FFFFFF", "#111111", "#C9A227", "#C0392B", "#1D3B8B"
_SILVER = "#AAB2BD"


async def _seed(db: AsyncSession) -> ValidationSeed:
    # `normal`/`dark` keep the two-panel geometry every pre-existing test in this file was
    # written against, so their assertions still mean what they meant.
    two_panel_style = uniform_style("TWO", panel_count=2)
    three_place = three_place_style()
    db.add_all([two_panel_style, three_place])
    await db.flush()

    def stole(
        name: str, methods: list[str], active: bool = True, style: StoleStyle | None = None
    ) -> StoleBase:
        fabric = colour(name, allowed_methods=methods)
        db.add(fabric)
        return StoleBase(
            colour=fabric,
            stole_style_id=(style or two_panel_style).id,
            base_price=120_000,
            stock_qty=10,
            is_active=active,
        )

    dark = stole("dark", ["vinyl"], style=two_panel_style)
    normal = stole("normal", ["sublimation", "vinyl"], style=two_panel_style)
    inactive = stole("inactive", ["sublimation", "vinyl"], active=False, style=two_panel_style)
    # A graduation stole: two panels, each its own platen and its own pressing (`core/panels`).
    # Panel 0 is x ∈ [0, 250]; panel 1 is x ∈ [290, 540].
    two_panel = stole("two panel", ["sublimation", "vinyl"], style=two_panel_style)
    # Three-place: the sides plus the 450 x 450 back at x ∈ [580, 1030], y ∈ [0, 450].
    three = stole("three place", ["sublimation", "vinyl"], style=three_place)
    db.add_all([dark, normal, inactive, two_panel, three])

    def vinyl(hex_: str, price: int, stock: int) -> VinylColor:
        return VinylColor(
            name_ar=hex_,
            name_en=hex_,
            hex=hex_,
            finish=VinylFinish.standard,
            price_per_press=price,
            stock_length_mm=stock,
        )

    db.add_all(
        [
            vinyl(_WHITE, 5_000, 20_000),
            vinyl(_BLACK, 5_000, 20_000),
            vinyl(_GOLD, 7_000, 20_000),
            vinyl(_RED, 5_000, 20_000),
            vinyl(_BLUE, 6_000, 20_000),
            vinyl(_SILVER, 7_000, 0),  # out of stock
        ]
    )
    # file_sha256 is the font's two-tier identity (§5.8-6): the validator now resolves and
    # verifies the real binary, so a row without a hash is not a realistic row.
    db.add(
        DesignFont(
            family_name="Cairo",
            supports_arabic=True,
            file_path="fonts/cairo.woff2",
            file_sha256=CAIRO_SHA256,
        )
    )

    def mark(name: str, active: bool) -> ClipArt:
        return ClipArt(
            name_ar=name,
            name_en=name,
            svg_path=_MARK_PATH,
            category="graduation",
            view_width_mm=int(_MARK_SIDE_MM),
            view_height_mm=int(_MARK_SIDE_MM),
            content_sha256="0" * 64,
            is_active=active,
        )

    active_mark = mark("square", True)
    retired_mark = mark("retired", False)
    db.add_all([active_mark, retired_mark])
    db.add(Setting(key=dv.MAX_VINYL_COLORS_SETTING, value="4"))

    # §5.7 customer images (Phase-5 T10): one asset for the owner under test and one belonging to a
    # *different* guest session, so the IDOR case can be exercised against a real foreign row.
    def asset(asset_id: uuid.UUID, session_id: str) -> UploadedAsset:
        return UploadedAsset(
            id=asset_id,
            user_id=None,
            session_id=session_id,
            original_filename="photo.png",
            stored_url=f"http://storage.test/media/assets/{asset_id.hex}.png",
            storage_key=f"assets/{asset_id.hex}.png",
            mime="image/png",
            size_bytes=1024,
            preflight_result={
                "kind": "image_dpi",
                "width_px": _IMAGE_PX[0],
                "height_px": _IMAGE_PX[1],
            },
            virus_scan_status=VirusScanStatus.pending,
        )

    db.add_all([asset(_ASSET_ID, _SESSION_ID), asset(_OTHER_ASSET_ID, _OTHER_SESSION_ID)])
    await db.flush()

    return ValidationSeed(
        dark_stole_id=dark.id,
        normal_stole_id=normal.id,
        inactive_stole_id=inactive.id,
        two_panel_stole_id=two_panel.id,
        three_place_stole_id=three.id,
        white_price=5_000,
        black_price=5_000,
        mark_id=active_mark.id,
        retired_mark_id=retired_mark.id,
    )


def _obj(**over: object) -> dict:
    """A Fabric-like text object (mm coordinates) with in-bounds, constraint-clean defaults."""
    base = {
        "type": "textbox",
        "text": "Grad",
        "fontFamily": "Cairo",
        "fontSize": 40,
        "left": 10,
        "top": 10,
        "fill": _WHITE,
        "charSpacing": 0,
        "textAlign": "center",
        "styles": {},
        "path": None,
        "angle": 0,
        "scaleX": 1,
        "scaleY": 1,
    }
    base.update(over)
    return base


def _mark(mark_id: int, **over: object) -> dict:
    """A placed clip-art object: a reference plus placement, never geometry (phase-5 Q3)."""
    base = {
        "type": "Path",
        "clipArtId": mark_id,
        "fill": _WHITE,
        "left": 10,
        "top": 10,
        "scaleX": 1,
        "scaleY": 1,
        "angle": 0,
    }
    base.update(over)
    return base


def _image(**over: object) -> dict:
    """A placed customer image: an ``assetId`` reference plus placement (§5.7, Phase-5 T10).

    ``src`` is present and points at the AWS/GCP link-local metadata address on purpose — every
    assertion below holds with it there, because neither tier ever reads it.

    Fabric holds a raster's intrinsic pixel count in ``width``/``height``, so the scale factors are
    what set the **placed** size in mm (1 unit = 1 mm, §5.4) — and the placed size is what §5.7's
    DPI rule is stated against.
    """
    base = {
        "type": "Image",
        "assetId": str(_ASSET_ID),
        "src": "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
        "left": 10,
        "top": 10,
        "width": _IMAGE_PX[0],
        "height": _IMAGE_PX[1],
        "scaleX": _SHARP_MM / _IMAGE_PX[0],
        "scaleY": (_SHARP_MM * _IMAGE_PX[1] / _IMAGE_PX[0]) / _IMAGE_PX[1],
        "angle": 0,
    }
    base.update(over)
    return base


def _owner(session_id: str = _SESSION_ID) -> asset_service.AssetOwner:
    return asset_service.AssetOwner(user_id=None, session_id=session_id)


def _canvas(*objects: dict) -> dict:
    return {"version": "6.9.1", "objects": list(objects)}


# --- Rejections (each a specific code) -----------------------------------------------------


async def test_dark_stole_rejects_sublimation(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.dark_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_obj(text="مبروك", fill="#0000FF")),
        )
    assert exc.value.code == dv.METHOD_NOT_ALLOWED


async def test_inactive_stole_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.inactive_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj()),
        )
    assert exc.value.code == dv.STOLE_INACTIVE


async def test_unknown_stole_rejected(db_session: AsyncSession) -> None:
    await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=999_999,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj()),
        )
    assert exc.value.code == dv.STOLE_NOT_FOUND


@pytest.mark.parametrize(
    "obj",
    [
        pytest.param({"type": "group", "objects": [], "left": 0, "top": 0}, id="group"),
        pytest.param({"type": "circle", "radius": 5, "left": 0, "top": 0}, id="circle"),
        pytest.param({"type": "rect", "width": 10, "height": 10}, id="rect"),
        pytest.param({"text": "no type at all", "left": 0, "top": 0}, id="untyped"),
    ],
)
async def test_unmanufacturable_object_type_rejected(obj: dict, db_session: AsyncSession) -> None:
    """§13.1 — an object the pipeline cannot build must never reach an order (Phase-5 T1).

    Before this check the validator accepted every one of these (there was no object-type rule at
    all) and the renderer refused them, so the design was quoted, paid for and frozen, and failed
    only when the shop tried to render its production files.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(obj),
        )
    assert exc.value.code == dv.UNSUPPORTED_OBJECT


async def test_object_type_is_checked_before_the_other_object_rules(
    db_session: AsyncSession,
) -> None:
    """An unbuildable object reports *that*, not a downstream complaint about its properties."""
    seed = await _seed(db_session)
    unbuildable = {
        # `image` moved into the registry at Phase-5 T10, so the sample here is a type the platform
        # still cannot manufacture. The property bait is the point, not the tag.
        "type": "rect",
        "fontFamily": "Nonexistent",  # would be FONT_NOT_FOUND on a text object
        "left": -500,  # …and OBJECT_OUT_OF_BOUNDS
        "top": 0,
        "width": 50,
        "height": 50,
    }
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(unbuildable),
        )
    assert exc.value.code == dv.UNSUPPORTED_OBJECT


@pytest.mark.parametrize("tag", ["Textbox", "textbox", "IText", "i-text", "Text"])
async def test_every_fabric_text_casing_still_passes(tag: str, db_session: AsyncSession) -> None:
    """The registry must not reject the editor's own output — v6 class names or v5 lowercase."""
    seed = await _seed(db_session)
    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_obj(type=tag)),
    )
    assert validated.stole_base_id == seed.normal_stole_id


async def test_unknown_font_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(fontFamily="Nonexistent")),
        )
    assert exc.value.code == dv.FONT_NOT_FOUND


async def test_out_of_stock_vinyl_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(fill=_SILVER)),
        )
    assert exc.value.code == dv.VINYL_COLOR_OUT_OF_STOCK


async def test_unknown_vinyl_color_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(fill="#ABCDEF")),  # no VinylColor with this hex
        )
    assert exc.value.code == dv.VINYL_COLOR_NOT_FOUND


async def test_fifth_distinct_color_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    objects = [
        _obj(fill=hex_, top=10 + i * 100)
        for i, hex_ in enumerate((_WHITE, _BLACK, _GOLD, _RED, _BLUE))
    ]
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(*objects),
        )
    assert exc.value.code == dv.TOO_MANY_COLORS


async def test_object_out_of_bounds_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    # left 240 + a ~112 mm wide "Grad" runs past the 250 mm platen edge.
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(left=240)),
        )
    assert exc.value.code == dv.OBJECT_OUT_OF_BOUNDS


# --- A design saved under the old placement (phase-7 D4 / Q1) --------------------------------
#
# The recorded defect (BUILD_STATE, 2026-09-03): the editor places and clamps by Fabric's **box**,
# the renderer inks by the **measured extent**, and the two disagree — an alef's ascender reaches
# ~0.1 mm further across the cross axis than the box says. A design saved before the placement fix
# is therefore refused for an overshoot no human can see, and the generic message tells the customer
# to "move it inside and try again": a movement of a tenth of a millimetre they cannot see and did
# not cause.
#
# The refusal is correct and stays a refusal — this is only about which message it carries. The two
# tests below are the two sides of that split, and both placements are **measured** against this
# file's two-panel fixture (panel 0 spans x=[0, 250]), not copied from the BUILD_STATE numbers,
# which were taken against the differently-shaped seeded `StoleBase 1`.


async def test_a_sub_millimetre_overshoot_gets_the_stale_placement_code(
    db_session: AsyncSession,
) -> None:
    """Ink escaping the panel by 0.4 mm reads as a stale file, not as a misplaced object.

    «اسم» at ``left=-2.4`` inks from x = **-0.400** against a panel starting at x = 0. The object is
    visually well inside the platen; only the measured extent is out, and only by four tenths of a
    millimetre. The customer's only useful action is to re-open the design so it is placed again,
    which is what this code's message says.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.two_panel_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(text="اسم", left=-2.4, top=10, fontSize=50)),
        )
    assert exc.value.code == dv.STALE_PLACEMENT


async def test_a_design_dragged_out_of_bounds_keeps_the_original_code(
    db_session: AsyncSession,
) -> None:
    """The discriminator splits the message only for an invisible overshoot.

    The same word at ``left=-20`` inks from x = **-18.000** — 18 mm off the panel, which the
    customer both caused and can see. Telling them to re-save would be nonsense; "move it inside"
    is the right instruction, so the original code stands.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.two_panel_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(text="اسم", left=-20, top=10, fontSize=50)),
        )
    assert exc.value.code == dv.OBJECT_OUT_OF_BOUNDS


# --- Exact bounds: measured, not estimated (§13.1 / §5.8-5, Phase-5 T2) ----------------------


async def test_arabic_that_the_phase3_estimate_falsely_rejected_now_fits(
    db_session: AsyncSession,
) -> None:
    """The point of the harfbuzz switch, as a number.

    ``مبروك للخريجين`` at 40 mm inks **243.92 mm** and fits the 250 mm platen. The Phase-3
    heuristic (14 chars × 40 × 0.7 × 1.3) called it **509.60 mm** — more than twice its real width —
    and rejected a design the shop can print perfectly well. Arabic shaping is exactly where a
    per-character estimate goes furthest wrong, which is why §13.1 requires harfbuzz here.
    """
    seed = await _seed(db_session)
    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_obj(text="مبروك للخريجين", left=0, top=10, textAlign="right")),
    )
    assert validated.printed_area_mm2 > 0


async def test_ink_past_the_platen_edge_is_still_rejected(db_session: AsyncSession) -> None:
    """Measuring is not the same as being lenient — real overhang is still refused."""
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            # ~244 mm of ink starting at x=100 runs ~94 mm past the 250 mm edge.
            canvas_json=_canvas(_obj(text="مبروك للخريجين", left=100, textAlign="right")),
        )
    assert exc.value.code == dv.OBJECT_OUT_OF_BOUNDS


async def test_rotated_arabic_in_a_fitted_box_is_accepted(db_session: AsyncSession) -> None:
    """The reported symptom (2026-08-28): a side print sitting visibly inside the platen, refused.

    The editor hugs a text box to the run's **shaped** width, so a rotated name occupies ~94 mm
    across a 250 mm platen and the customer sees clear margin on every edge. The renderer's wrapper
    measured each grapheme in its *isolated* form and summed them (~116 mm for this name), decided
    the line overflowed its own box, and broke it in two. The second line stacks one line-height
    further across the platen — off the edge — so the bounds check refused a design that fits, with
    ``design.object_out_of_bounds`` and no way for the customer to act on it.
    """
    seed = await _seed(db_session)
    font = render_fonts.resolve_font("Cairo", CAIRO_SHA256)

    def advance(value: str) -> float:
        return text_extent(value, font, font_size_mm=50.0, direction="rtl").advance_mm

    text = "خريج"
    # The box `autoFitWidth` sets: the widest prefix (what `ShapedTextbox` reports) + 2 mm slack.
    box = max(advance(text[: i + 1]) for i in range(len(text))) + 2.0
    assert sum(advance(char) for char in text) > box  # the isolated-sum wrap would break this

    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        # Turned 90° for a side print, then clamped inside the platen exactly as the editor does:
        # the box turns about (left, top), so it occupies x ∈ [left - height, left].
        canvas_json=_canvas(
            _obj(
                text=text,
                fontSize=50,
                width=box,
                angle=90,
                left=120,
                top=640,
                direction="rtl",
                textAlign="right",
                splitByGrapheme=True,
            )
        ),
    )
    assert validated.printed_area_mm2 > 0


async def test_measured_area_is_reported_for_pricing(db_session: AsyncSession) -> None:
    """The §4 ``printed_area_cost`` input: real inked area, and more glyphs means more of it."""
    seed = await _seed(db_session)

    async def area(text: str) -> float:
        validated = await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_obj(text=text, left=0, textAlign="right")),
        )
        return validated.printed_area_mm2

    small, large = await area("مبروك"), await area("مبروك للخريجين")
    assert 0 < small < large
    # Ink, not bounding box: the area of the glyph outlines is a fraction of the box they occupy.
    assert large < 250 * 60


# --- §5.4 manufacturing minimums (Phase-4 Q6, built in T2) -----------------------------------


async def test_text_below_the_minimum_height_is_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    db_session.add(Setting(key=dv.MIN_TEXT_HEIGHT_SETTING, value="6"))
    await db_session.flush()

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_obj(fontSize=4)),
        )
    assert exc.value.code == dv.TEXT_TOO_SMALL


async def test_scaling_down_a_large_font_still_trips_the_minimum(
    db_session: AsyncSession,
) -> None:
    """The threshold is the *effective* height — a 40 mm font at 0.1× is a 4 mm letter."""
    seed = await _seed(db_session)
    db_session.add(Setting(key=dv.MIN_TEXT_HEIGHT_SETTING, value="6"))
    await db_session.flush()

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_obj(fontSize=40, scaleY=0.1, scaleX=0.1)),
        )
    assert exc.value.code == dv.TEXT_TOO_SMALL


async def test_no_threshold_row_means_no_threshold(db_session: AsyncSession) -> None:
    """A shop that has not measured its press must not have its orders refused (Rule 4)."""
    seed = await _seed(db_session)  # seeds no min-height row
    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_obj(fontSize=2)),
    )
    assert validated.stole_base_id == seed.normal_stole_id


async def test_hairline_vinyl_stroke_is_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    db_session.add(Setting(key=dv.MIN_VINYL_STROKE_SETTING, value="1"))
    await db_session.flush()

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(stroke=_BLACK, strokeWidth=0.2)),
        )
    assert exc.value.code == dv.VINYL_STROKE_TOO_THIN


async def test_the_stroke_minimum_measures_the_narrowest_band(db_session: AsyncSession) -> None:
    """A non-uniformly scaled stroke is only as weedable as its thinnest edge (Phase-5 T6).

    Fabric does not set ``strokeUniform`` on design text, so squashing an object to 15 % height
    a comfortable 2 mm stroke into a 0.3 mm sliver along its top and bottom edges — unweedable, even
    though the left and right edges stay a full 2 mm. T2 scaled by the *larger* axis and let this
    through; §5.4 asks whether the shop can weed it, and the answer is decided at the narrow edge.
    """
    seed = await _seed(db_session)
    db_session.add(Setting(key=dv.MIN_VINYL_STROKE_SETTING, value="1"))
    await db_session.flush()

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(stroke=_BLACK, strokeWidth=2, scaleX=1.0, scaleY=0.15)),
        )
    assert exc.value.code == dv.VINYL_STROKE_TOO_THIN


async def test_a_uniformly_scaled_stroke_is_measured_at_its_scaled_width(
    db_session: AsyncSession,
) -> None:
    """The counterpart: scaling *up* uniformly makes a sub-threshold stroke legal, because the band
    really is wider on every edge. The threshold is about printed millimetres, not the raw prop."""
    seed = await _seed(db_session)
    db_session.add(Setting(key=dv.MIN_VINYL_STROKE_SETTING, value="1"))
    await db_session.flush()

    # 0.6 mm nominal × 2 = a 1.2 mm band — over the threshold the raw property would fail.
    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(
            _obj(
                text="A",
                fontSize=10,
                fill=_WHITE,
                stroke=_BLACK,
                strokeWidth=0.6,
                scaleX=2.0,
                scaleY=2.0,
            )
        ),
    )
    assert len(validated.press_pass_prices) == 2  # fill + stroke, both stocked


async def test_the_stroke_minimum_is_vinyl_only(db_session: AsyncSession) -> None:
    """Sublimation lays down ink, which has no weeding limit — the thin-stroke rule is about vinyl.

    A hairline stroke that would be rejected on vinyl (``test_hairline_vinyl_stroke_is_rejected``)
    is **accepted** on sublimation, where a stroke is simply paint (Phase-5 T6, Q6): no weeding
    limit, and no vinyl stock lookup on the stroke colour either.
    """
    seed = await _seed(db_session)
    db_session.add(Setting(key=dv.MIN_VINYL_STROKE_SETTING, value="1"))
    await db_session.flush()

    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_obj(stroke=_BLACK, strokeWidth=0.2)),
    )
    assert validated.press_pass_prices == []  # sublimation: the stroke is paint, not a cut layer


# --- Text stroke (Phase-5 T6): a stroke colour is a second vinyl colour ------------------------


async def test_stroke_colour_counts_as_its_own_vinyl_colour(db_session: AsyncSession) -> None:
    """§5.7/Q6: a stroked letter is two cut layers — the fill colour and the stroke colour.

    Like clip art, no code special-cases the stroke for this: it joins the distinct-colour set, the
    stock check, the cap and the §4 ``press_pass_cost`` — a stroke raises the quote by one colour.
    """
    seed = await _seed(db_session)
    result = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(_obj(text="Grad", fill=_WHITE, stroke=_GOLD, strokeWidth=2)),
    )
    # Fill white + stroke gold → two distinct press passes.
    assert sorted(result.press_pass_prices) == sorted([seed.white_price, 7_000])
    assert result.printed_area_mm2 > 0


async def test_stroke_colour_is_checked_against_vinyl_stock(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(fill=_WHITE, stroke=_SILVER, strokeWidth=2)),  # stroke o.o.s.
        )
    assert exc.value.code == dv.VINYL_COLOR_OUT_OF_STOCK


async def test_stroke_counts_towards_the_colour_cap(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)  # cap = 4
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(
                _obj(text="a", fill=_WHITE, top=10),
                _obj(text="b", fill=_BLACK, top=100),
                _obj(text="c", fill=_GOLD, top=200),
                _obj(text="d", fill=_RED, top=300, stroke=_BLUE, strokeWidth=2),  # the fifth colour
            ),
        )
    assert exc.value.code == dv.TOO_MANY_COLORS


async def test_a_zero_width_stroke_colour_is_ignored(db_session: AsyncSession) -> None:
    """Fabric paints a stroke only when both a colour and a width are set — so a colour with
    ``strokeWidth`` 0 draws nothing and must not add a cut layer or a press pass."""
    seed = await _seed(db_session)
    result = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(_obj(fill=_WHITE, stroke=_GOLD, strokeWidth=0)),
    )
    assert result.press_pass_prices == [seed.white_price]


# --- Property parity with the renderer (T1's rule, one level down) ----------------------------


@pytest.mark.parametrize(
    "override",
    [
        pytest.param({"flipX": True}, id="flipX"),
        pytest.param({"flipY": True}, id="flipY"),
        pytest.param({"fill": "rgb(255,0,0)"}, id="non-hex-fill"),
        pytest.param({"fill": None}, id="no-fill"),
        # A stroke *width* with a colour the pipeline cannot separate into its own cut layer — the
        # same hole the non-hex fill closes, one property over (Phase-5 T6).
        pytest.param({"stroke": "rgb(0,0,0)", "strokeWidth": 3}, id="non-hex-stroke"),
    ],
)
async def test_properties_the_renderer_refuses_are_rejected(
    override: dict, db_session: AsyncSession
) -> None:
    """Accepted before T2 and refused by ``build_scene`` — the T1 bug at the property level.

    A *valid* (hex-coloured) stroke is no longer here: T6 makes it a supported, manufacturable
    property — see the text-stroke tests below.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_obj(**override)),
        )
    assert exc.value.code == dv.UNSUPPORTED_PROPERTY


async def test_a_non_hex_fill_can_no_longer_dodge_the_vinyl_colour_rules(
    db_session: AsyncSession,
) -> None:
    """The hole the fill check closes: ``_check_vinyl_colors`` skips anything that is not hex.

    Before T2 a vinyl design could name its colour ``rgb(170,178,189)`` and slip past the stock
    check, the colour cap and the press-pass count entirely — and be priced as if it used no vinyl
    at all.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(fill="rgb(170,178,189)")),  # the out-of-stock silver
        )
    assert exc.value.code == dv.UNSUPPORTED_PROPERTY


async def test_shorthand_hex_is_the_same_colour_as_its_long_form(
    db_session: AsyncSession,
) -> None:
    """``#fff`` and ``#FFFFFF`` are one stocked colour and one press pass, as the cut files see."""
    seed = await _seed(db_session)
    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(_obj(fill="#fff"), _obj(fill="#FFFFFF", top=200)),
    )
    assert validated.press_pass_prices == [seed.white_price]


# --- Fonts must be resolvable, not merely catalogued (§5.8-6) --------------------------------


async def test_a_font_row_without_a_usable_binary_is_rejected(db_session: AsyncSession) -> None:
    """The row exists but this server cannot shape it — so it cannot manufacture it either.

    Distinct from ``font_not_found``: the catalogue is fine, the deployment is not. Refusing at the
    quote surfaces it while the customer is designing instead of after they have paid.
    """
    seed = await _seed(db_session)
    db_session.add(
        DesignFont(
            family_name="Ghost",
            supports_arabic=False,
            file_path="fonts/ghost.woff2",
            file_sha256="0" * 64,  # no such binary on disk
        )
    )
    await db_session.flush()

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_obj(fontFamily="Ghost")),
        )
    assert exc.value.code == dv.FONT_UNAVAILABLE


async def test_a_text_object_naming_no_font_is_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_obj(fontFamily="")),
        )
    assert exc.value.code == dv.FONT_NOT_FOUND


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"styles": {"0": {"fill": "#FF0000"}}}, dv.ARABIC_PER_CHAR_STYLES),
        ({"charSpacing": 50}, dv.ARABIC_CHAR_SPACING),
        ({"textAlign": "justify"}, dv.ARABIC_JUSTIFY),
        ({"path": [["M", 0, 0], ["L", 10, 10]]}, dv.ARABIC_CURVED),
        # The curve the platform actually draws by is the `curvature` scalar (Phase-5 T7); the
        # serialized `path` above is the geometry Fabric emits beside it. Both are refused.
        ({"curvature": 60}, dv.ARABIC_CURVED),
        ({"curvature": -60}, dv.ARABIC_CURVED),
    ],
)
async def test_arabic_structural_constraints(
    db_session: AsyncSession, override: dict, code: str
) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(text="مبروك", **override)),
        )
    assert exc.value.code == code


@pytest.mark.parametrize(
    "control",
    ["\u202a", "\u202b", "\u202d", "\u202e", "\u2066", "\u2067", "\u2068", "\u2069"],
)
async def test_explicit_bidi_codes_are_refused_by_name(
    db_session: AsyncSession, control: str
) -> None:
    """A mixed line is itemised and shaped correctly; an *overridden* one is refused (UAX #9 X).

    The render tier resolves ``خريج 2026`` into its two directional runs, which is what keeps the
    year reading forwards. What it will not do is honour an explicit embedding or override code —
    those change what the line says and a subset cannot resolve them faithfully. Refused here with
    its own code rather than through ``design.unrenderable``'s backstop, which that backstop's own
    docstring asks for.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(text=f"خريج{control}2026")),
        )
    assert exc.value.code == dv.BIDI_UNSUPPORTED


async def test_a_year_inside_an_arabic_line_is_accepted(db_session: AsyncSession) -> None:
    """The seeded template line validates — mixed direction is ordinary text, not a violation.

    The point of the itemiser is that this design is *buildable*: before it, the line validated
    here too and then printed its year backwards.
    """
    seed = await _seed(db_session)
    result = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(_obj(text="خريج 2026", fill=_WHITE)),
    )
    assert result.stole_base_id == seed.normal_stole_id


async def test_a_width_with_no_stroke_colour_paints_nothing_and_is_accepted(
    db_session: AsyncSession,
) -> None:
    """The template regression (found by hand 2026-09-12, broken since Phase-5 T6 on 2026-08-27).

    Fabric's own defaults for a text object are ``strokeWidth: 1`` with ``stroke: null``. A seeded
    template stores **neither** key, so enlivening one through ``loadFromJSON`` and serialising it
    back produced a width with no colour — and this check read "has a stroke" as *width alone* and
    refused it. Every ready-made design therefore failed its first live quote with
    ``design.unsupported_property``, for sixteen days.

    A width with no colour paints nothing, which is how every other tier already reads it:
    ``_stroke_scale`` returns 0.0, ``render/scene`` skips on ``stroke_hex is None``,
    ``used-colors.ts`` counts no colour, and the toolbar's ``hasStroke`` requires both.
    """
    seed = await _seed(db_session)
    for stroke in (None, "", "   "):
        result = await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(text="مبروك", fill=_WHITE, stroke=stroke, strokeWidth=1)),
        )
        assert result.stole_base_id == seed.normal_stole_id


@pytest.mark.parametrize("stroke", ["rgb(255,0,0)", "red", "hsl(0,100%,50%)"])
async def test_a_painted_stroke_the_pipeline_cannot_name_is_still_refused(
    db_session: AsyncSession, stroke: str
) -> None:
    """The rule the fix above had to keep: a painted stroke is a second cut layer.

    `_check_vinyl_colors` skips a non-hex stroke, so without this a stroked design could dodge the
    stock check and the colour cap entirely by sending `rgb(255,0,0)`.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(text="Grad", fill=_WHITE, stroke=stroke, strokeWidth=2)),
        )
    assert exc.value.code == dv.UNSUPPORTED_PROPERTY


async def test_latin_text_allows_char_spacing(db_session: AsyncSession) -> None:
    """The §5.8 rejections gate on Arabic content — Latin text may carry charSpacing (§13.1)."""
    seed = await _seed(db_session)
    result = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(_obj(text="Grad", charSpacing=50, fill=_WHITE)),
    )
    assert result.press_pass_prices == [seed.white_price]


# --- Happy paths ---------------------------------------------------------------------------


async def test_valid_vinyl_design_passes(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    result = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(
            _obj(text="مبروك", fill=_WHITE, top=10),
            _obj(text="التخرج", fill=_BLACK, top=200),
        ),
    )
    assert result.stole_base_id == seed.normal_stole_id
    assert result.base_price == 120_000
    assert result.method == "vinyl"
    # Two distinct in-stock colours → two press passes.
    assert sorted(result.press_pass_prices) == sorted([seed.white_price, seed.black_price])


async def test_valid_sublimation_design_has_no_press_passes(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    result = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        # Sublimation uses a free hex picker — fills are not matched to VinylColor rows.
        canvas_json=_canvas(_obj(text="مبروك", fill="#3366CC")),
    )
    assert result.method == "sublimation"
    assert result.press_pass_prices == []


# --- Clip art (Phase-5 T4) -----------------------------------------------------------------


async def test_clip_art_mark_validates_and_counts_as_its_own_vinyl_colour(
    db_session: AsyncSession,
) -> None:
    """§5.7: a mark is recolourable and snaps to the vinyl palette — so its fill is a press pass.

    No code in the validator special-cases clip art for this. The colour rules read every object's
    fill, so a mark joins the stock check, the colour cap and the §4 ``press_pass_cost`` the moment
    the renderer can build one. The test is here to say that it *does*, not that it was added.
    """
    seed = await _seed(db_session)
    result = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(
            _obj(text="Grad", fill=_WHITE),
            _mark(seed.mark_id, fill=_GOLD, left=10, top=200),
        ),
    )
    # Two distinct fills → two press passes, the mark's colour priced like any other (§4).
    assert sorted(result.press_pass_prices) == sorted([5_000, 7_000])


async def test_clip_art_fill_is_checked_against_vinyl_stock(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_mark(seed.mark_id, fill=_SILVER)),  # out of stock
        )
    assert exc.value.code == dv.VINYL_COLOR_OUT_OF_STOCK


async def test_clip_art_counts_towards_the_colour_cap(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)  # cap = 4
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(
                _obj(text="a", fill=_WHITE, top=10),
                _obj(text="b", fill=_BLACK, top=100),
                _obj(text="c", fill=_GOLD, top=200),
                _obj(text="d", fill=_RED, top=300),
                _mark(seed.mark_id, fill=_BLUE, top=400),  # the fifth colour
            ),
        )
    assert exc.value.code == dv.TOO_MANY_COLORS


async def test_retired_clip_art_is_rejected_with_its_own_code(db_session: AsyncSession) -> None:
    """A saved design can outlive the mark it was built with — that is not a tamper (phase-5 Q3).

    §3 designs are first-class and resumable, so the shop retiring a mark leaves real customers
    holding designs that reference it. They get a code of their own, distinct from "no such mark",
    because the actionable advice differs: replace the mark, versus nothing you can do.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_mark(seed.retired_mark_id)),
        )
    assert exc.value.code == dv.CLIP_ART_INACTIVE


async def test_unknown_clip_art_reference_is_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_mark(999_999)),
        )
    assert exc.value.code == dv.CLIP_ART_NOT_FOUND


@pytest.mark.parametrize(
    "reference",
    [
        pytest.param({}, id="absent"),
        pytest.param({"clipArtId": None}, id="null"),
        pytest.param({"clipArtId": "7"}, id="string"),
        pytest.param({"clipArtId": True}, id="bool"),
        pytest.param({"clipArtId": 0}, id="zero"),
        pytest.param({"clipArtId": -3}, id="negative"),
    ],
)
async def test_clip_art_object_naming_no_usable_row_is_rejected(
    reference: dict, db_session: AsyncSession
) -> None:
    """A path object carrying geometry but no usable reference names no artwork at all.

    ``True`` is in the list because ``bool`` is an ``int`` subclass in Python — a canvas sending
    ``"clipArtId": true`` must not be read as a reference to row 1.
    """
    seed = await _seed(db_session)
    obj = {"type": "Path", "path": "M0 0 L10 10", "fill": _WHITE, "left": 0, "top": 0}
    obj.update(reference)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(obj),
        )
    assert exc.value.code == dv.CLIP_ART_NOT_FOUND


async def test_clip_art_bounds_come_from_the_row_not_from_the_client(
    db_session: AsyncSession,
) -> None:
    """Rule 3 / §13.1: the mark is measured from the library's geometry, whatever the object claims.

    The object declares a tiny ``width``/``height`` and carries its own ``path`` — both are the
    client's word for it and both are ignored. The row's 100 mm square placed at x = 200 runs off
    the 250 mm platen, and the validator says so.
    """
    seed = await _seed(db_session)
    hostile = _mark(
        seed.mark_id,
        left=200,
        top=10,
        width=2,
        height=2,
        path="M0 0 L1 1 Z",  # the client's own geometry — never consulted
    )
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(hostile),
        )
    assert exc.value.code == dv.OBJECT_OUT_OF_BOUNDS


async def test_a_mark_inside_the_platen_passes(db_session: AsyncSession) -> None:
    """The other half of the bounds claim: the same mark, placed to fit, is accepted."""
    seed = await _seed(db_session)
    result = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_mark(seed.mark_id, left=150, top=10)),  # 150 + 100 = the 250 mm edge
    )
    assert result.method == PrintMethod.sublimation.value


async def test_clip_art_adds_its_measured_ink_to_the_priced_area(
    db_session: AsyncSession,
) -> None:
    """The §4 ``printed_area_cost`` input counts a mark's real filled area, scale included."""
    seed = await _seed(db_session)

    async def area(*objects: dict) -> float:
        result = await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(*objects),
        )
        return result.printed_area_mm2

    text_only = await area(_obj(text="Grad"))
    with_mark = await area(_obj(text="Grad"), _mark(seed.mark_id, top=300))
    half_size = await area(_obj(text="Grad"), _mark(seed.mark_id, top=300, scaleX=0.5, scaleY=0.5))

    # A 100 mm square is 10 000 mm² of ink; at half scale it is a quarter of that (§4).
    assert with_mark - text_only == pytest.approx(_MARK_SIDE_MM**2, abs=0.01)
    assert half_size - text_only == pytest.approx(_MARK_SIDE_MM**2 / 4, abs=0.01)


# --- Two-panel stoles: a panel is one pressing (§5.4, `core/panels`; 2026-08-28) --------------


async def test_design_on_both_panels_is_accepted(db_session: AsyncSession) -> None:
    """The point of panels: each side of the stole carries its own text and both are printable."""
    seed = await _seed(db_session)

    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.two_panel_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(
            _obj(text="مبروك", left=10, top=100),
            _obj(text="خريج", left=_SECOND_PANEL_LEFT_MM + 10, top=100),
        ),
    )

    assert validated.printed_area_mm2 > 0


async def test_object_stranded_between_the_panels_is_rejected(db_session: AsyncSession) -> None:
    """Ink in the gap is on the garment's seam, on neither platen — nothing presses it."""
    seed = await _seed(db_session)

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.two_panel_stole_id,
            method=PrintMethod.sublimation,
            # Starts 5 mm before the first panel's right edge and runs into the gap.
            canvas_json=_canvas(_obj(text="مبروك", left=245, top=100, textAlign="left")),
        )
    assert exc.value.code == dv.OBJECT_OUT_OF_BOUNDS


async def test_object_past_the_last_panel_edge_is_rejected(db_session: AsyncSession) -> None:
    """A wider canvas is not a licence to drift right — the far panel still has an outer edge."""
    seed = await _seed(db_session)

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.two_panel_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(
                _obj(text="مبروك", left=_SECOND_PANEL_LEFT_MM + 240, top=100, textAlign="left")
            ),
        )
    assert exc.value.code == dv.OBJECT_OUT_OF_BOUNDS


async def test_one_colour_on_both_panels_is_two_press_passes(db_session: AsyncSession) -> None:
    """Each panel goes on the platen as its own job (product owner, 2026-08-28).

    The same white on both panels is two pressings, so the §4 ``press_pass_cost`` is charged twice
    — the press does the work twice.
    """
    seed = await _seed(db_session)

    one_panel = await dv.validate_design(
        db_session,
        stole_base_id=seed.two_panel_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(_obj(text="مبروك", fill=_WHITE, left=10, top=100)),
    )
    both_panels = await dv.validate_design(
        db_session,
        stole_base_id=seed.two_panel_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(
            _obj(text="مبروك", fill=_WHITE, left=10, top=100),
            _obj(text="خريج", fill=_WHITE, left=_SECOND_PANEL_LEFT_MM + 10, top=100),
        ),
    )

    assert one_panel.press_pass_prices == [seed.white_price]
    assert both_panels.press_pass_prices == [seed.white_price, seed.white_price]


async def test_two_objects_of_one_colour_on_one_panel_is_still_one_press_pass(
    db_session: AsyncSession,
) -> None:
    """A pass presses a colour onto a panel, not an object — the same colour twice is one pass."""
    seed = await _seed(db_session)

    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.two_panel_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(
            _obj(text="مبروك", fill=_WHITE, left=10, top=100),
            _obj(text="خريج", fill=_WHITE, left=10, top=400),
        ),
    )

    assert validated.press_pass_prices == [seed.white_price]


async def test_the_colour_cap_counts_colours_not_pressings(db_session: AsyncSession) -> None:
    """Repeating a colour on the second panel must not consume cap headroom (cap = 4).

    Four distinct colours carried on both panels is eight pressings but still four colours: the cap
    is an inventory and complexity limit, not a limit on how often the press closes.
    """
    seed = await _seed(db_session)
    objects = []
    for index, hex_ in enumerate((_WHITE, _BLACK, _GOLD, _RED)):
        objects.append(_obj(text="مبروك", fill=hex_, left=10, top=100 + index * 200))
        objects.append(
            _obj(text="مبروك", fill=hex_, left=_SECOND_PANEL_LEFT_MM + 10, top=100 + index * 200)
        )

    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.two_panel_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(*objects),
    )

    assert len(validated.press_pass_prices) == 8


# --- Curved/arc text, Latin only (SPEC §5.7, §5.8 item 4, Phase-5 T7) ---------------------------


async def test_a_curve_the_flat_box_would_have_passed_is_rejected(db_session: AsyncSession) -> None:
    """The T7 bounds claim: the platen check follows the arc, not the object's box.

    The same "Grad" at the same place is fine flat — its box sits comfortably below the platen's top
    edge — and its arch swings the ink clean off it. Nothing in the validator computes that: the
    renderer places the glyphs on the arc and :mod:`design_metrics` measures where they landed, so
    a curve is bounds-checked for free and cannot be sized by the client (§13.1, Rule 3).
    """
    seed = await _seed(db_session)
    flat = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_obj(left=20, top=5, width=200)),
    )
    assert flat.printed_area_mm2 > 0

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_obj(left=20, top=5, width=200, curvature=100)),
        )
    assert exc.value.code == dv.OBJECT_OUT_OF_BOUNDS


async def test_a_curve_that_stays_on_the_platen_is_accepted_and_priced(
    db_session: AsyncSession,
) -> None:
    """Path-aware does not mean pessimistic — a curve with room around it is an ordinary design."""
    seed = await _seed(db_session)
    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(_obj(left=20, top=400, width=200, curvature=60)),
    )
    assert validated.press_pass_prices == [seed.white_price]
    assert validated.printed_area_mm2 > 0


async def test_curving_does_not_change_how_much_ink_is_laid_down(db_session: AsyncSession) -> None:
    """Bending a run moves the ink; it does not create or destroy any (§4 `printed_area_cost`).

    Worth pinning because the curved branch measures grapheme by grapheme where the straight one
    measures a whole shaped line — a different accounting of the *same* glyphs, which must still
    total the same area.
    """
    seed = await _seed(db_session)
    common = {"left": 20, "top": 400, "width": 200}
    flat = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_obj(**common)),
    )
    curved = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_obj(**common, curvature=70)),
    )
    assert curved.printed_area_mm2 == pytest.approx(flat.printed_area_mm2, rel=0.01)


# --- §5.7 customer images (Phase-5 T10) ----------------------------------------------------
#
# Three rules, each with its own code: sublimation only, a reference that resolves to an asset this
# session owns, and the DPI floor re-checked **at the placed size**. The last is the one that
# cannot be settled at upload — the same file passes at 100 mm and fails at 250 mm.


async def test_an_image_is_rejected_on_a_vinyl_design(db_session: AsyncSession) -> None:
    """§5.7: *"permitted for sublimation only (vinyl cannot reproduce photographs)"*.

    Its own code, not a generic refusal: "you cannot put a photograph on a vinyl stole" is
    something the customer can act on — switch method, or use clip art.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_image()),
            asset_owner=_owner(),
        )
    assert exc.value.code == dv.IMAGE_NOT_ALLOWED_FOR_VINYL


async def test_a_sharp_image_on_a_sublimation_design_is_accepted(
    db_session: AsyncSession,
) -> None:
    """The happy path — and the SSRF demonstration.

    The object's ``src`` names ``169.254.169.254`` throughout this file and the design validates
    anyway, because nothing reads it: the row is resolved from ``assetId`` and the renderer reads
    bytes through ``storage_key``. The address is not blocked, it is never fetched.

    The area term also proves a raster is priced as ink: 100 x 66.7 mm of full coverage is an order
    of magnitude more than the same design's text, which is exactly why §4's ``printed_area_cost``
    matters once images exist (phase-5 §1 finding 3).
    """
    seed = await _seed(db_session)
    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_image()),
        asset_owner=_owner(),
    )
    expected_mm2 = _SHARP_MM * (_SHARP_MM * _IMAGE_PX[1] / _IMAGE_PX[0])
    assert validated.printed_area_mm2 == pytest.approx(expected_mm2, rel=1e-6)


@pytest.mark.parametrize(
    ("override", "case"),
    [
        pytest.param({"assetId": None}, "no reference at all", id="missing"),
        pytest.param({"assetId": "not-a-uuid"}, "a malformed reference", id="malformed"),
        pytest.param(
            {"assetId": "a0000000-0000-4000-8000-00000000dead"},
            "a reference to no row",
            id="unknown",
        ),
        pytest.param(
            {"assetId": str(_OTHER_ASSET_ID)},
            "another customer's asset (the IDOR case)",
            id="foreign",
        ),
    ],
)
async def test_an_unresolvable_or_foreign_asset_is_one_indistinguishable_code(
    override: dict, case: str, db_session: AsyncSession
) -> None:
    """All four failures answer the same code, deliberately (§13.1 + anti-enumeration).

    A distinguishable "that asset exists but is not yours" would turn the public quote endpoint
    into an oracle for other customers' uploads — the same boundary ``services/design`` and
    ``services/assets`` already hold, where a foreign id 404s exactly like a missing one.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_image(**override)),
            asset_owner=_owner(),
        )
    assert exc.value.code == dv.IMAGE_ASSET_NOT_FOUND, case


async def test_an_image_cannot_be_validated_without_an_owner(db_session: AsyncSession) -> None:
    """No session, no image. The safe direction, and unreachable from the editor.

    ``POST /pricing/quote`` is deliberately unauthenticated, so the owner is optional there. An
    unattributable request must not be able to print a stranger's photograph — and the same asset
    validates fine one line later once an owner is supplied, so this is the owner check firing and
    not something else.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_image()),
            asset_owner=None,
        )
    assert exc.value.code == dv.IMAGE_ASSET_NOT_FOUND

    await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(_image()),
        asset_owner=_owner(),
    )


async def test_scaling_the_same_image_up_pushes_it_below_the_dpi_floor(
    db_session: AsyncSession,
) -> None:
    """§5.7's rule is stated at *placed* size, and this is why that matters (phase-5 Q7).

    The same 1200 px file, the same row, the same thresholds — only the scale changes. At 100 mm it
    is 304.8 DPI and prints; at 235 mm it is 129.7 DPI and is **blocked**, not warned: §9 makes
    preflight advisory, but §9 governs upload products, and a photograph pressed at 130 DPI onto a
    stole is a reprint. The blown-up placement still fits the platen, so this is the resolution
    rule failing and not the §5.4 bounds check.
    """
    seed = await _seed(db_session)
    blown_up = _image(
        scaleX=_BLURRY_MM / _IMAGE_PX[0],
        scaleY=(_BLURRY_MM * _IMAGE_PX[1] / _IMAGE_PX[0]) / _IMAGE_PX[1],
    )
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(blown_up),
            asset_owner=_owner(),
        )
    assert exc.value.code == dv.IMAGE_RESOLUTION_TOO_LOW


async def test_a_warn_level_image_still_prints(db_session: AsyncSession) -> None:
    """Between the floor and the warn level a design is accepted — the warning is the editor's job.

    150 mm puts this file at 203 DPI: under the 300 warn level, over the 150 floor. §5.7 says
    *warn* below 300, and a validator that blocked here would be enforcing a rule the spec does not
    state.
    """
    seed = await _seed(db_session)
    warn_sized = _image(
        scaleX=150.0 / _IMAGE_PX[0],
        scaleY=(150.0 * _IMAGE_PX[1] / _IMAGE_PX[0]) / _IMAGE_PX[1],
    )
    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(warn_sized),
        asset_owner=_owner(),
    )
    assert validated.method == PrintMethod.sublimation.value


async def test_the_dpi_floor_is_a_setting_row(db_session: AsyncSession) -> None:
    """Rule 4, demonstrated rather than asserted: change the row, flip the verdict.

    The design is byte-identical across both calls and the asset is untouched. Only
    ``configurator.min_image_dpi`` moves — from the spec's 150 to 400 — and the placement that
    printed at 304.8 DPI is now refused. No restart, no deploy, no code change.
    """
    seed = await _seed(db_session)
    canvas = _canvas(_image())

    await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=canvas,
        asset_owner=_owner(),
    )

    db_session.add(Setting(key=asset_service.MIN_IMAGE_DPI_SETTING, value="400"))
    await db_session.flush()

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=canvas,
            asset_owner=_owner(),
        )
    assert exc.value.code == dv.IMAGE_RESOLUTION_TOO_LOW


async def test_the_dpi_check_reads_the_placed_size_not_the_bounding_box(
    db_session: AsyncSession,
) -> None:
    """A rotated placement is judged on what it prints, not on the box it occupies.

    Turned 45°, a 100 x 66.7 mm image has a ~118 mm-wide bounding box — so a check that divided
    pixels by *bounds* would report a lower DPI and could refuse a placement that prints perfectly
    well. The measurement seam reports the transformed basis vectors instead, which are
    rotation-invariant, so the verdict is unchanged by the turn.
    """
    seed = await _seed(db_session)
    turned = _image(angle=45, left=120, top=200)
    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.sublimation,
        canvas_json=_canvas(turned),
        asset_owner=_owner(),
    )
    # Area is invariant under rotation too, so the pricing input does not move either.
    expected_mm2 = _SHARP_MM * (_SHARP_MM * _IMAGE_PX[1] / _IMAGE_PX[0])
    assert validated.printed_area_mm2 == pytest.approx(expected_mm2, rel=1e-6)


async def test_an_image_out_of_the_print_area_is_rejected_like_any_object(
    db_session: AsyncSession,
) -> None:
    """A raster is ordinary ink for §5.4: it must fit a panel like every other object."""
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_image(left=-50)),
            asset_owner=_owner(),
        )
    assert exc.value.code == dv.OBJECT_OUT_OF_BOUNDS


# --- §7 personalisation fields (Phase-6 T1) ---------------------------------------------------
#
# A master design marks text objects as fields; the class order fills each in per graduate. The
# canvas carries a **key**, never the substituted text (Rule 3), so these rules are about whether a
# claimed field is one the platform can actually fill in — checked before fonts, clip art or
# measurement, because "can this be personalised" is the same kind of structural question as "can
# this be printed".


async def test_a_field_on_a_clip_art_object_is_rejected(db_session: AsyncSession) -> None:
    """Substitution writes a name into ``text``; a path has nowhere to put one."""
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_mark(seed.mark_id, personalizationField="name")),
        )
    assert exc.value.code == dv.FIELD_ON_NON_TEXT


async def test_a_field_on_an_image_object_is_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.sublimation,
            canvas_json=_canvas(_image(personalizationField="name")),
            asset_owner=_owner(),
        )
    assert exc.value.code == dv.FIELD_ON_NON_TEXT


@pytest.mark.parametrize(
    "key",
    [
        "",  # a claim with nothing to identify
        "   ",
        "Name",  # the key is machinery, not a label
        "1name",
        "name-2",
        "../name",  # §7 item 6 makes a key part of a production folder name
        "الاسم",  # an Arabic header is expected at import; an Arabic key is not
        "a" * 33,
        42,  # not a string at all — kept as a claim by the reader, rejected as a key here
        True,
    ],
)
async def test_an_unusable_field_key_is_rejected(key: object, db_session: AsyncSession) -> None:
    """A malformed claim is never read as ordinary text (§13.1 — reject, never silently correct).

    Reading it as text is the quiet failure this code exists to prevent: the design validates, the
    class order is placed, and every graduate's stole is pressed with the placeholder on it.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(_obj(personalizationField=key)),
        )
    assert exc.value.code == dv.FIELD_KEY_INVALID


async def test_per_character_styles_on_a_field_are_rejected(db_session: AsyncSession) -> None:
    """Fabric indexes ``styles`` by character position, and a field's content changes.

    Style character 0 of the placeholder gold and the styling lands on whatever letter happens to
    sit there in each graduate's name — a design that validated, priced and froze, then printed
    wrong. §5.8 item 1 already requires uniform styling; the Arabic branch enforces it for Arabic
    content, and a field needs it whatever the script, because its text is not what was typed.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(
                _obj(
                    text="Name",
                    personalizationField="name",
                    styles={"0": {"0": {"fill": _GOLD}}},
                )
            ),
        )
    assert exc.value.code == dv.FIELD_PER_CHAR_STYLES


async def test_more_fields_than_the_cap_are_rejected(db_session: AsyncSession) -> None:
    seed = await _seed(db_session)
    db_session.add(Setting(key=dv.MAX_PERSONALIZATION_FIELDS_SETTING, value="2"))
    await db_session.flush()

    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas(
                _obj(text="A", personalizationField="name", top=10),
                _obj(text="B", personalizationField="department", top=70),
                _obj(text="C", personalizationField="graduation_year", top=130),
            ),
        )
    assert exc.value.code == dv.TOO_MANY_FIELDS


async def test_the_cap_counts_distinct_fields_not_objects(db_session: AsyncSession) -> None:
    """A stole hangs as two panels and the name belongs on both — that is one field, not two."""
    seed = await _seed(db_session)
    db_session.add(Setting(key=dv.MAX_PERSONALIZATION_FIELDS_SETTING, value="1"))
    await db_session.flush()

    validated = await dv.validate_design(
        db_session,
        stole_base_id=seed.two_panel_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(
            _obj(text="الاسم", personalizationField="name", left=10),
            _obj(text="الاسم", personalizationField="name", left=_SECOND_PANEL_LEFT_MM + 10),
        ),
    )
    assert validated.method == PrintMethod.vinyl.value


async def test_a_master_with_fields_validates_like_any_other_design(
    db_session: AsyncSession,
) -> None:
    """Field marking changes no existing path (phase-6 Q19).

    A design with fields is still an ordinary design: it validates, and its pricing snapshot is the
    same one the PricingService has consumed since Phase 3 — the placeholder text is priced exactly
    as drawn, because until a row is substituted that *is* what would be pressed.
    """
    seed = await _seed(db_session)
    marked = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(_obj(text="الاسم", personalizationField="name")),
    )
    plain = await dv.validate_design(
        db_session,
        stole_base_id=seed.normal_stole_id,
        method=PrintMethod.vinyl,
        canvas_json=_canvas(_obj(text="الاسم")),
    )
    assert marked == plain


async def test_the_object_type_is_still_checked_before_the_field_rules(
    db_session: AsyncSession,
) -> None:
    """An unmanufacturable object claiming a field reports the *manufacturing* problem.

    Telling the customer their field key is on the wrong kind of object would point them at the
    second problem when the first is that the object cannot be printed at all.
    """
    seed = await _seed(db_session)
    with pytest.raises(dv.DesignValidationError) as exc:
        await dv.validate_design(
            db_session,
            stole_base_id=seed.normal_stole_id,
            method=PrintMethod.vinyl,
            canvas_json=_canvas({"type": "circle", "fill": _WHITE, "personalizationField": "name"}),
        )
    assert exc.value.code == dv.UNSUPPORTED_OBJECT
