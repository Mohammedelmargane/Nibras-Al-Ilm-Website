"""Validator ⇄ renderer capability parity (SPEC §13.1, §6, Rules 1/3 — Phase-5 T1).

The invariant that lets Phase 5 add design capabilities safely:

    **Every object type the design validator accepts, the production renderer can build.**

It belongs to neither module, so it is asserted here, against both at once. The direction matters —
the danger is accepting an order the shop cannot manufacture, which is exactly what happened before
this task: ``validate_design`` had no object-type rule at all, so a design carrying an ``image``
object was quoted, added to a cart, checked out and frozen, and failed only when ``build_scene``
refused it at proof-render time. By then the customer has paid and the order can only be cancelled.
(``image`` is a *supported* type as of Phase-5 T10, which is the invariant working: it entered the
registry in the same commit that gave it a validator rule and a renderer builder.)

**This file is a forcing function, not a description.** :data:`_SAMPLES` must cover
``SUPPORTED_OBJECT_TYPES`` exactly, and every sample must survive *both* tiers. A later task that
adds a tag to the registry without a validator rule *and* a renderer builder fails here — which is
the point: the registry is a promise that both halves exist.
"""

from __future__ import annotations

import uuid
from io import BytesIO

import pytest
from app.core.fabric import SUPPORTED_OBJECT_TYPES
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.configurator import ClipArt, DesignFont, PrintMethod, StoleBase
from app.services import assets as asset_service
from app.services import design_validation as dv
from app.services.render import fonts as render_fonts
from app.services.render.scene import ImageSource, SceneError, build_scene
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, uniform_style

# The seeded Cairo binary (T4 SEED_FONT_HASHES) — the renderer needs a verified font to outline.
CAIRO_SHA = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"

WIDTH_MM = 250.0
HEIGHT_MM = 1600.0
WHITE = "#ffffff"

# A seeded clip-art mark with a fixed id, so the static sample below can reference it: a 40 mm
# square, normalised exactly as `core.svgclipart` emits (mm, bbox top-left at the origin, closed).
MARK_ID = 4242
MARK_PATH = "M0 0H40V40H0Z"

# A seeded customer image with a fixed id, for the same reason as the mark above. 1200 x 800 px
# placed at 40 x 26.7 mm resolves far above the §5.7 floor, so the sample is about *capability*
# rather than about resolution — the DPI rule has its own tests.
ASSET_ID = uuid.UUID("a55e7000-0000-4000-8000-000000000001")
ASSET_PX = (1200, 800)
ASSET_PLACED_MM = (40.0, 26.666)
GUEST_SESSION = "parity-session"


def _png(width: int, height: int) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), (30, 60, 90)).save(buffer, format="PNG")
    return buffer.getvalue()


ASSET_SOURCE = ImageSource(mime="image/png", data=_png(*ASSET_PX))
ASSET_OWNER = asset_service.AssetOwner(user_id=None, session_id=GUEST_SESSION)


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


def _image_sample() -> dict:
    """A minimal placed customer image (Phase-5 T10) — a reference plus placement.

    ``src`` names a link-local metadata address on purpose. The sample passes both tiers *with it
    there*, which is the demonstration: neither the validator nor the renderer reads it, so the SSRF
    case is closed by nothing ever fetching a client URL rather than by a blocklist.
    """
    return {
        "type": "Image",
        "assetId": str(ASSET_ID),
        "src": "http://169.254.169.254/latest/meta-data/",
        "left": 10,
        "top": 10,
        "width": ASSET_PX[0],
        "height": ASSET_PX[1],
        # Scaled down to the placed size above — a 1200 px-wide object at scale 1 would be 1200 mm
        # across and off this 250 mm platen.
        "scaleX": ASSET_PLACED_MM[0] / ASSET_PX[0],
        "scaleY": ASSET_PLACED_MM[1] / ASSET_PX[1],
    }


# One buildable sample per supported type. **Add an entry here when you add a type to the
# registry** — the coverage assertion below fails until you do, and the round-trip test then
# requires the type to actually work in both tiers.
_SAMPLES: dict[str, dict] = (
    {tag: _text_sample(tag) for tag in ("textbox", "text", "i-text", "itext")}
    | {"path": _clip_art_sample()}
    | {"image": _image_sample()}
)

# Types the platform cannot manufacture today. Clip art left this list at T4 and the customer image
# at T10 (both are `_SAMPLES` entries now); the rest follow as each task builds both halves.
_UNSUPPORTED: tuple[dict, ...] = (
    {"type": "group", "objects": []},
    {"type": "rect", "width": 10, "height": 10},
    {"type": "circle", "radius": 5},
    {"type": "polygon", "points": []},
    {"left": 0, "top": 0},  # no `type` at all
)


@pytest.fixture(scope="module")
def fonts() -> dict[str, render_fonts.ResolvedFont]:
    return {"Cairo": render_fonts.resolve_font("Cairo", CAIRO_SHA)}


async def _seed_stole(db: AsyncSession) -> int:
    style = uniform_style(panel_count=1, width=int(WIDTH_MM), height=int(HEIGHT_MM))
    fabric = colour("Parity")
    db.add_all([style, fabric])
    await db.flush()
    stole = StoleBase(
        stole_colour_id=fabric.id,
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
    db.add(
        UploadedAsset(
            id=ASSET_ID,
            user_id=None,
            session_id=GUEST_SESSION,
            original_filename="mark.png",
            stored_url="http://storage.test/media/assets/parity.png",
            storage_key="assets/parity.png",
            mime="image/png",
            size_bytes=len(ASSET_SOURCE.data or b""),
            preflight_result={
                "kind": "image_dpi",
                "width_px": ASSET_PX[0],
                "height_px": ASSET_PX[1],
            },
            # Cleared: §9's gate (T4) blocks the render otherwise; see test_virusscan.py.
            virus_scan_status=VirusScanStatus.clean,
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
        asset_owner=ASSET_OWNER,
    )
    assert validated.stole_base_id == stole_id

    scene = build_scene(
        canvas,
        width_mm=WIDTH_MM,
        height_mm=HEIGHT_MM,
        fonts=fonts,
        clip_art={MARK_ID: MARK_PATH},
        images={ASSET_ID: ASSET_SOURCE},
    )
    # "Produced geometry" is asked of paths **or** images: a raster is content that draws, and it
    # emits no path at all (Phase-5 T10). Narrowing this to `scene.paths` would silently exempt
    # every future non-vector capability from the invariant this file exists to hold.
    assert scene.paths or scene.images, (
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
            asset_owner=ASSET_OWNER,
        )
    assert rejected.value.code == dv.UNSUPPORTED_OBJECT

    with pytest.raises(SceneError):
        build_scene(
            canvas,
            width_mm=WIDTH_MM,
            height_mm=HEIGHT_MM,
            fonts=fonts,
            clip_art={MARK_ID: MARK_PATH},
            images={ASSET_ID: ASSET_SOURCE},
        )
