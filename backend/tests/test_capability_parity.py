"""Validator ⇄ renderer capability parity (SPEC §13.1, §6, Rules 1/3 — Phase-5 T1).

The invariant that lets Phase 5 add design capabilities safely:

    **Every object type the design validator accepts, the production renderer can build.**

It belongs to neither module, so it is asserted here, against both at once. The direction matters —
the danger is accepting an order the shop cannot manufacture, which is exactly what happened before
this task: ``validate_design`` had no object-type rule at all, so a design carrying an ``image``
object was quoted, added to a cart, checked out and frozen, and failed only when ``build_scene``
refused it at proof-render time. By then the customer has paid and the order can only be cancelled.

**This file is a forcing function, not a description.** :data:`_SAMPLES` must cover
``SUPPORTED_OBJECT_TYPES`` exactly, and every sample must survive *both* tiers. A later task that
adds a tag to the registry without a validator rule *and* a renderer builder fails here — which is
the point: the registry is a promise that both halves exist.
"""

from __future__ import annotations

import pytest
from app.core.fabric import SUPPORTED_OBJECT_TYPES
from app.models.configurator import ClipArt, DesignFont, PrintMethod, StoleBase
from app.services import design_validation as dv
from app.services.render import fonts as render_fonts
from app.services.render.scene import SceneError, build_scene
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import uniform_style

# The seeded Cairo binary (T4 SEED_FONT_HASHES) — the renderer needs a verified font to outline.
CAIRO_SHA = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"

WIDTH_MM = 250.0
HEIGHT_MM = 1600.0
WHITE = "#ffffff"

# A seeded clip-art mark with a fixed id, so the static sample below can reference it: a 40 mm
# square, normalised exactly as `core.svgclipart` emits (mm, bbox top-left at the origin, closed).
MARK_ID = 4242
MARK_PATH = "M0 0H40V40H0Z"


def _text_sample(tag: str) -> dict:
    """A minimal, in-bounds, constraint-clean object of Fabric text type ``tag``."""
    return {
        "type": tag,
        "text": "Grad",
        "fontFamily": "Cairo",
        "fontSize": 20,
        "fill": WHITE,
        "left": 10,
        "top": 10,
        "width": 100,
        "direction": "ltr",
        "textAlign": "left",
    }


def _clip_art_sample() -> dict:
    """A minimal placed clip-art mark (Phase-5 T4) — a reference plus placement, never geometry."""
    return {
        "type": "Path",
        "clipArtId": MARK_ID,
        "fill": WHITE,
        "left": 10,
        "top": 10,
        "scaleX": 1,
        "scaleY": 1,
    }


# One buildable sample per supported type. **Add an entry here when you add a type to the
# registry** — the coverage assertion below fails until you do, and the round-trip test then
# requires the type to actually work in both tiers.
_SAMPLES: dict[str, dict] = {
    tag: _text_sample(tag) for tag in ("textbox", "text", "i-text", "itext")
} | {"path": _clip_art_sample()}

# Types the platform cannot manufacture today. Clip art left this list at T4 (it is a `_SAMPLES`
# entry now); images (T10) and their kin follow as each task builds both halves.
_UNSUPPORTED: tuple[dict, ...] = (
    {"type": "image", "src": "http://169.254.169.254/latest/meta-data/", "width": 50, "height": 50},
    {"type": "group", "objects": []},
    {"type": "rect", "width": 10, "height": 10},
    {"type": "circle", "radius": 5},
    {"left": 0, "top": 0},  # no `type` at all
)


@pytest.fixture(scope="module")
def fonts() -> dict[str, render_fonts.ResolvedFont]:
    return {"Cairo": render_fonts.resolve_font("Cairo", CAIRO_SHA)}


async def _seed_stole(db: AsyncSession) -> int:
    style = uniform_style(panel_count=1, width=int(WIDTH_MM), height=int(HEIGHT_MM))
    db.add(style)
    await db.flush()
    stole = StoleBase(
        name_ar="اختبار",
        name_en="Parity",
        hex="#111111",
        fabric_type="polyester",
        allowed_methods=["sublimation", "vinyl"],
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=10,
        is_active=True,
    )
    db.add(stole)
    db.add(
        DesignFont(
            family_name="Cairo",
            supports_arabic=True,
            file_path="fonts/cairo.woff2",
            file_sha256=CAIRO_SHA,
        )
    )
    db.add(
        ClipArt(
            id=MARK_ID,
            name_ar="مربع",
            name_en="Square",
            svg_path=MARK_PATH,
            category="test",
            view_width_mm=40,
            view_height_mm=40,
            content_sha256="0" * 64,
            is_active=True,
        )
    )
    await db.flush()
    return stole.id


def test_every_supported_type_has_a_sample() -> None:
    """The registry and this file's coverage cannot drift apart silently."""
    assert set(_SAMPLES) == set(SUPPORTED_OBJECT_TYPES), (
        "SUPPORTED_OBJECT_TYPES changed without updating _SAMPLES. A type belongs in the registry "
        "only once the validator accepts it and build_scene can build it — add a sample here and "
        "let the round-trip test prove both."
    )


def test_no_unsupported_sample_is_secretly_supported() -> None:
    """Guards the negative half of the suite from going vacuous as the registry grows."""
    for obj in _UNSUPPORTED:
        tag = str(obj.get("type", "")).lower()
        assert tag not in SUPPORTED_OBJECT_TYPES, (
            f"{tag!r} is now in SUPPORTED_OBJECT_TYPES — move it from _UNSUPPORTED to _SAMPLES so "
            "it is tested as a working capability rather than as a rejection."
        )


@pytest.mark.db
@pytest.mark.parametrize("tag", sorted(_SAMPLES))
async def test_a_supported_type_survives_both_tiers(
    tag: str, db_session: AsyncSession, fonts: dict
) -> None:
    """Accepted by the validator **and** buildable by the renderer — the invariant itself."""
    stole_id = await _seed_stole(db_session)
    canvas = {"version": "6.9.1", "objects": [_SAMPLES[tag]]}

    validated = await dv.validate_design(
        db_session,
        stole_base_id=stole_id,
        method=PrintMethod.sublimation,
        canvas_json=canvas,
    )
    assert validated.stole_base_id == stole_id

    scene = build_scene(
        canvas,
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts=fonts,
        clip_art={MARK_ID: MARK_PATH},
    )
    assert scene.paths, (
        f"{tag!r} is in SUPPORTED_OBJECT_TYPES and passed validation but produced no geometry — "
        "an accepted design that would render as a blank artefact."
    )


@pytest.mark.db
@pytest.mark.parametrize("obj", _UNSUPPORTED, ids=lambda o: str(o.get("type", "untyped")).lower())
async def test_an_unsupported_type_is_refused_by_both_tiers(
    obj: dict, db_session: AsyncSession, fonts: dict
) -> None:
    """Both tiers say no to the same input, and the validator says it first (§13.1)."""
    stole_id = await _seed_stole(db_session)
    canvas = {"version": "6.9.1", "objects": [obj]}

    with pytest.raises(dv.DesignValidationError) as rejected:
        await dv.validate_design(
            db_session,
            stole_base_id=stole_id,
            method=PrintMethod.sublimation,
            canvas_json=canvas,
        )
    assert rejected.value.code == dv.UNSUPPORTED_OBJECT

    with pytest.raises(SceneError):
        build_scene(
            canvas,
            width_mm=WIDTH_MM,
            height_mm=HEIGHT_MM,
            fonts=fonts,
            clip_art={MARK_ID: MARK_PATH},
        )
