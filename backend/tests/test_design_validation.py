"""Design validator — the Rule-3 server authority (SPEC §13.1, §5.8, §5.1, §14 — non-negotiable).

Exercises ``services.design_validation.validate_design`` against ``nibras_test`` (rolled back per
test): the §13.1 re-validation (stole active, method allowed, fonts real, colours in stock, colour
cap, print-area bounds) and the §5.8 Arabic structural rejections. Each failing case asserts its
*specific* machine code (never a silent correction); the happy paths assert the ``ValidatedDesign``
pricing snapshot the PricingService consumes.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from app.models.configurator import DesignFont, PrintMethod, StoleBase, VinylColor, VinylFinish
from app.models.setting import Setting
from app.services import design_validation as dv
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db


@dataclass
class ValidationSeed:
    dark_stole_id: int  # allowed_methods = ["vinyl"] only
    normal_stole_id: int  # ["sublimation", "vinyl"]
    inactive_stole_id: int
    white_price: int
    black_price: int


# Five in-stock vinyl colours + one out of stock (the §5.1 greyed swatch).
_WHITE, _BLACK, _GOLD, _RED, _BLUE = "#FFFFFF", "#111111", "#C9A227", "#C0392B", "#1D3B8B"
_SILVER = "#AAB2BD"


async def _seed(db: AsyncSession) -> ValidationSeed:
    def stole(name: str, methods: list[str], active: bool = True) -> StoleBase:
        return StoleBase(
            name_ar=name,
            name_en=name,
            hex="#111111",
            fabric_type="polyester",
            allowed_methods=methods,
            print_area_width_mm=250,
            print_area_height_mm=1600,
            base_price=120_000,
            stock_qty=10,
            is_active=active,
        )

    dark = stole("dark", ["vinyl"])
    normal = stole("normal", ["sublimation", "vinyl"])
    inactive = stole("inactive", ["sublimation", "vinyl"], active=False)
    db.add_all([dark, normal, inactive])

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
    db.add(DesignFont(family_name="Cairo", supports_arabic=True, file_path="fonts/cairo.woff2"))
    db.add(Setting(key=dv.MAX_VINYL_COLORS_SETTING, value="4"))
    await db.flush()

    return ValidationSeed(
        dark_stole_id=dark.id,
        normal_stole_id=normal.id,
        inactive_stole_id=inactive.id,
        white_price=5_000,
        black_price=5_000,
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
        pytest.param({"type": "image", "src": "x.png", "left": 10, "top": 10}, id="image"),
        pytest.param({"type": "Path", "path": "M0 0 L10 10", "left": 0, "top": 0}, id="path"),
        pytest.param({"type": "group", "objects": [], "left": 0, "top": 0}, id="group"),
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
        "type": "image",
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


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"styles": {"0": {"fill": "#FF0000"}}}, dv.ARABIC_PER_CHAR_STYLES),
        ({"charSpacing": 50}, dv.ARABIC_CHAR_SPACING),
        ({"textAlign": "justify"}, dv.ARABIC_JUSTIFY),
        ({"path": [["M", 0, 0], ["L", 10, 10]]}, dv.ARABIC_CURVED),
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
