// The §5.6 stole preview: which assets the composite draws, how strongly, and where they sit.
//
// §5.6 refuses a flat fill ("it looks synthetic and undersells the product") and asks for three
// layers instead: a silhouette tinted from `stole_base.hex`, a fixed fold/shadow overlay composited
// with `globalCompositeOperation = 'multiply'`, and the design on top with a treatment that makes it
// read as printed *onto* cloth. `StoleCanvas` builds that out of Fabric objects; this module owns
// the two numbers and the arithmetic, so they stay checkable off-DOM (CONVENTIONS §Frontend tests).
//
// **Nothing here ever reaches a print file.** Every object the preview creates is
// `excludeFromExport: true`, so it is skipped by the canvas → store sync, by the remount staging and
// by `deriveUsedColors` (Rule 1). The preview exists for one viewer, on one screen.
//
// Pure and Fabric-free so it is unit-checkable in vitest's node environment.

import type { Panel } from "./panels";

// The two swappable assets. **This is the whole of the Q10 contract**: the placeholders in
// `public/stole/` are generated stand-ins, and replacing those two files with real artwork is the
// entire change — no code moves. See `public/stole/README.md` for what a replacement must satisfy.
export const STOLE_SILHOUETTE_SRC = "/stole/silhouette.svg";
export const STOLE_FOLD_OVERLAY_SRC = "/stole/fold-overlay.png";

// Layer 2 — the cloth's own folds and shadows, at full strength. The asset is authored near-white
// because `multiply` against white is a no-op: the texture darkens where a fold is and leaves the
// tint alone everywhere else, which is what lets **one overlay serve every stole colour** (§5.6).
export const FOLD_OVERLAY_OPACITY = 1;

// Layer 3 — §5.6's "subtle … treatment to suggest fabric contact", drawn as a second, weaker pass of
// the *same* asset **above** the design rather than as an opacity written onto the design objects.
//
// That distinction is Rule 1, not a stylistic preference. `opacity` is a serialized Fabric property:
// setting it on a customer's text would carry a preview effect into `canvas.toJSON()`, through the
// §13.1 validator and into the §6 production render, where it would come out as a faded print. A
// second overlay pass gets the same read — the folds darken the lettering exactly as they darken the
// cloth around it — while touching no design object at all.
export const FABRIC_CONTACT_OPACITY = 0.35;

// An asset's intrinsic pixel size, as Fabric reports it once loaded.
export interface AssetSize {
  width: number;
  height: number;
}

// Where a preview asset sits on one panel, in the canvas's millimetre space (§5.4).
export interface PreviewPlacement {
  left: number;
  top: number;
  scaleX: number;
  scaleY: number;
}

// Stretch an asset to cover a panel exactly.
//
// **Non-uniformly, and deliberately.** §5.6 requires one overlay asset for every stole, and a style's
// panels are not one shape: a side strip is 250 × 1600 and the back yoke is 450 × 450, a 6.4:1 against
// a 1:1. No single asset preserves both aspects, so an aspect-preserving fit would either leave bare
// canvas down the sides of the yoke or overflow the strip. A soft fold texture and a plain silhouette
// both survive the stretch; artwork that would not is artwork authored against the wrong contract,
// which is why `public/stole/README.md` states it.
//
// The result covers the panel's print area exactly — the extent the flat backdrop occupied before
// this existed. Giving the cloth a margin beyond the print area would change what `canvasSize`
// spans, and is a separate change.
export function fitToPanel(asset: AssetSize, panel: Panel): PreviewPlacement {
  // A zero-sized asset means the image never decoded. Fall back to an unscaled placement rather
  // than emitting Infinity/NaN into a Fabric transform, which renders nothing and logs nothing.
  const scaleX = asset.width > 0 ? panel.width / asset.width : 1;
  const scaleY = asset.height > 0 ? panel.height / asset.height : 1;
  return { left: panel.left, top: panel.top, scaleX, scaleY };
}
