"""Sublimation transfer output — a true-size, mirrored, colour-corrected PDF (SPEC §6, Rules 1/4).

The first of the three §6 output families. A sublimation transfer is printed onto paper and pressed
**face-down** onto the fabric, so the artefact carries three non-negotiable properties, each of
which wastes a stole and a sheet of transfer paper per unit if it is wrong:

1. **True physical size** — the PDF's media box is the stole's print area plus the bleed, in real
   millimetres, so the press operator prints at 100% with no scaling dialogue in the loop (§5.4).
2. **Horizontally mirrored** — the design is reversed on X, since pressing face-down flips it back.
3. **Outlines only** — the geometry arrives already outlined from T5/T6, so no font is embedded and
   no live text object exists in the file (Rule 1 / §6 "Both"). This module never shapes text; it
   transforms and serialises what the scene already holds.

**Colour correction (§6, phase-4 Q5).** Printed sublimation ink does not match the on-screen
preview, so every fill passes through a correction table held in ``Setting`` rows (Rule 4 — a shop
recalibrates without a deploy). The table has two layers: an exact **swatch map** for colours the
shop has measured against a physical test print, consulted first, and a per-channel **gain/offset
curve** for everything else — sublimation lets a customer pick any hex, so the curve covers the
rest of the space.
Both ship as **identity**, so output is correct-by-construction until someone calibrates.

    ⚠ The correction table must be calibrated against a physical test print (§6). Until it is, the
    shipped identity table passes the design's colours through unchanged — which is honest, not
    accurate: it means "no correction has been measured yet", not "this printer needs none".

Rendering is a pure function of a T6 :class:`~app.services.render.scene.Scene` plus a resolved
profile; only :func:`load_sublimation_profile` touches the database, and storing the bytes is T10's
job.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from io import BytesIO
from typing import TYPE_CHECKING

import cairosvg
from fontTools.misc.transform import Transform
from PIL import Image, UnidentifiedImageError

from app.services.render.scene import ImageSource, Scene, SceneError
from app.services.render.settings import load_setting_values, to_float

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# --- Setting keys (Rule 4 — every value here is a DB row, seeded with an identity default) -------

BLEED_MM_SETTING = "production.sublimation.bleed_mm"
CORRECTION_PREFIX = "production.sublimation.correction"
CORRECTION_SWATCHES_SETTING = f"{CORRECTION_PREFIX}.swatches"
CHANNELS = ("r", "g", "b")

# Defaults used when a row is absent or unparseable — they mirror the seed exactly. §6 specifies the
# 3 mm bleed; it lives in a Setting so a different press/paper can be accommodated without a deploy,
# and the constant here is only the fallback.
DEFAULT_BLEED_MM = 3.0
DEFAULT_GAIN = 1.0
DEFAULT_OFFSET = 0.0


@dataclass(frozen=True)
class ColorCorrection:
    """The §6 sublimation correction table: measured swatches first, then a per-channel curve.

    ``swatches`` maps a design colour to the value that prints correctly for it (both lowercase hex)
    — the direct output of calibrating against a physical test print. Anything not measured runs
    through ``channel = clamp(gain * channel + offset)``. The identity table (empty map, unit gains,
    zero offsets) leaves every colour untouched.
    """

    swatches: dict[str, str] = field(default_factory=dict)
    gains: tuple[float, float, float] = (DEFAULT_GAIN,) * 3
    offsets: tuple[float, float, float] = (DEFAULT_OFFSET,) * 3

    def apply(self, hex_color: str) -> str:
        """Correct one ``#rrggbb`` colour for print; unknown input is returned unchanged."""
        value = hex_color.strip().lower()
        measured = self.swatches.get(value)
        if measured is not None:
            return measured
        if len(value) != 7 or not value.startswith("#"):
            return value  # not a plain #rrggbb (the scene normalises, so this is defensive)
        try:
            channels = [int(value[i : i + 2], 16) for i in (1, 3, 5)]
        except ValueError:
            return value
        corrected = [
            max(0, min(255, round(channel * gain + offset)))
            for channel, gain, offset in zip(channels, self.gains, self.offsets, strict=True)
        ]
        return "#" + "".join(f"{channel:02x}" for channel in corrected)

    def apply_raster(self, source: ImageSource) -> ImageSource:
        """Correct one embedded raster for print (§5.7 images through the §6 correction table).

        **The per-channel curve only.** The measured ``swatches`` map names *design colours* — the
        hexes a customer picked and the shop measured on a test print — and a photograph has none;
        applying a swatch substitution to every pixel that happened to match would repaint parts of
        an image the shop never measured. The curve is the layer that covers the rest of the colour
        space, and that is exactly what a raster is.

        **An identity table returns the source untouched, without decoding it.** That is the shipped
        state, so the ordinary render never pays a decode and a decompression bomb never gets to
        allocate; a shop only reaches the decoding branch once it has actually calibrated.

        The alternative — leaving rasters alone — would mean a calibrated shop pressing corrected
        text beside an uncorrected photograph on the same sheet, which is precisely the on-screen /
        on-fabric divergence the table exists to remove.
        """
        if self.is_identity or source.data is None:
            return source
        try:
            with Image.open(BytesIO(source.data)) as opened:
                image = opened.convert("RGBA")
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
            # Loud: a transfer with an uncorrected (or missing) image is a wasted stole and a wasted
            # sheet, and the operator would have no way to tell by looking (§13.1).
            raise SceneError(f"embedded image could not be colour-corrected: {exc}") from exc

        red, green, blue, alpha = image.split()
        corrected = [
            band.point(
                lambda value, gain=gain, offset=offset: max(
                    0, min(255, round(value * gain + offset))
                )
            )
            for band, gain, offset in zip((red, green, blue), self.gains, self.offsets, strict=True)
        ]
        out = BytesIO()
        Image.merge("RGBA", (*corrected, alpha)).save(out, format="PNG")
        # Always PNG out: the correction is applied in RGBA to preserve any transparency the
        # background-removal step produced, and a JPEG cannot carry it.
        return replace(source, mime="image/png", data=out.getvalue())

    @property
    def is_identity(self) -> bool:
        """Whether this table changes nothing — i.e. no calibration has been recorded yet (§6)."""
        return (
            not self.swatches
            and self.gains == (DEFAULT_GAIN,) * 3
            and self.offsets == (DEFAULT_OFFSET,) * 3
        )


@dataclass(frozen=True)
class SublimationProfile:
    """The press-specific render parameters, all sourced from ``Setting`` rows (Rule 4)."""

    bleed_mm: float = DEFAULT_BLEED_MM
    correction: ColorCorrection = field(default_factory=ColorCorrection)


async def load_sublimation_profile(db: AsyncSession) -> SublimationProfile:
    """Read the bleed + correction table from ``Setting`` rows (§6, Rule 4).

    A missing or unparseable row falls back to its identity default rather than raising: an
    uncalibrated shop must still get a correct-by-construction transfer, and a typo in one channel
    must not take the whole production pipeline down.
    """
    keys = [BLEED_MM_SETTING, CORRECTION_SWATCHES_SETTING]
    keys += [
        f"{CORRECTION_PREFIX}.{channel}_{kind}"
        for channel in CHANNELS
        for kind in ("gain", "offset")
    ]
    values = await load_setting_values(db, keys)

    swatches: dict[str, str] = {}
    raw_swatches = values.get(CORRECTION_SWATCHES_SETTING)
    if raw_swatches:
        try:
            parsed = json.loads(raw_swatches)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            swatches = {
                str(source).strip().lower(): str(target).strip().lower()
                for source, target in parsed.items()
            }

    correction = ColorCorrection(
        swatches=swatches,
        gains=tuple(  # type: ignore[arg-type]
            to_float(values.get(f"{CORRECTION_PREFIX}.{channel}_gain"), DEFAULT_GAIN)
            for channel in CHANNELS
        ),
        offsets=tuple(  # type: ignore[arg-type]
            to_float(values.get(f"{CORRECTION_PREFIX}.{channel}_offset"), DEFAULT_OFFSET)
            for channel in CHANNELS
        ),
    )
    return SublimationProfile(
        bleed_mm=to_float(values.get(BLEED_MM_SETTING), DEFAULT_BLEED_MM),
        correction=correction,
    )


def sublimation_scene(scene: Scene, *, profile: SublimationProfile) -> Scene:
    """The scene as it is imaged on the transfer: mirrored on X, inset by the bleed, corrected.

    The mirror and the bleed inset are **one** affine transform baked into the path coordinates
    (``x → bleed + width - x``, ``y → bleed + y``), so the page carries no group transform.
    Mirroring reverses every contour together, so nonzero-winding fills — the counters inside
    glyphs — survive.

    A raster cannot have coordinates rewritten, so the same transform is composed onto its placement
    matrix instead (§5.7 customer images, Phase-5 T10) — the pixels flip with it, which is what a
    face-down press needs.
    """
    bleed = profile.bleed_mm
    mirror = Transform().translate(bleed + scene.width_mm, bleed).scale(-1.0, 1.0)
    return (
        scene.transformed(
            mirror,
            width_mm=scene.width_mm + 2 * bleed,
            height_mm=scene.height_mm + 2 * bleed,
        )
        .recolored(profile.correction.apply)
        # A customer image gets the same correction as everything else on the sheet — see
        # `ColorCorrection.apply_raster`. The mirror needed no special case: `transformed` composes
        # it onto each raster's placement, and a negative-determinant matrix flips the pixels.
        .map_images(profile.correction.apply_raster)
    )


def render_sublimation_pdf(scene: Scene, *, profile: SublimationProfile) -> bytes:
    """Render a T6 scene to the §6 sublimation transfer PDF.

    Vector, at true physical size plus bleed on all four edges, horizontally mirrored, colours
    corrected, and containing **no text object and no embedded font** — the glyphs arrived as
    outlines from T5/T6 (Rule 1). Returns the PDF bytes; persisting them is T10's job.
    """
    svg = sublimation_scene(scene, profile=profile).to_svg()
    return cairosvg.svg2pdf(bytestring=svg.encode("utf-8"))
