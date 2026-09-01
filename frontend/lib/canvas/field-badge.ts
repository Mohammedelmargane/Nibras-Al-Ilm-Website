// Where the §7 "this text is filled in per graduate" badge is drawn, in screen pixels.
//
// A marked field looks exactly like ordinary text — same glyphs, same colour — so without a marker
// on the canvas the customer has no way to tell the box the class list will overwrite from the box
// that prints as typed. `StoleCanvas` draws the marker in an `after:render` handler; this module is
// the arithmetic behind it, kept pure and off-DOM like `bounds.ts` / `viewport.ts` / `curve.ts`
// (CONVENTIONS §8: a number that only reproduces in a browser is a number nothing guards).
//
// **Screen space, not scene space.** The outline follows the object, but the chip is chrome: it
// stays one legible size whether the customer has pinched to 40% or 400%, which it cannot do if it
// is drawn in millimetres and scaled by the viewport with everything else.

import type { Box } from "./bounds";

// A rectangle in canvas *element* pixels — the coordinate system an `after:render` context is in,
// the viewport transform already unwound.
export interface ScreenRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface BadgeLayout {
  // The dashed frame around the object's ink.
  outline: ScreenRect;
  // The filled key chip.
  chip: ScreenRect;
  // Where the key string starts, vertically centred in the chip (draw with `textBaseline: "middle"`).
  label: { x: number; y: number };
}

// Chip metrics, in screen pixels. Editor chrome, not a manufacturing rule — nothing a shop would
// ever want to configure, which is what keeps these constants and not `Setting` rows (Rule 4).
export const BADGE_CHIP_HEIGHT = 16;
export const BADGE_CHIP_PAD_X = 5;
export const BADGE_FONT_PX = 11;
// Space between the chip and the outline it labels.
const CHIP_GAP = 3;

// A scene box (canvas millimetres, §5.4) as it appears on screen.
//
// `lib/canvas/viewport.ts` is the only thing that ever writes the viewport transform, and every one
// of its functions returns `[z, 0, 0, z, tx, ty]` — no rotation, no skew — so this is a scale and a
// translate rather than a general 2×3 multiply. If that ever stops being true, this is one of the
// places that has to be told.
export function toScreen(box: Box, vpt: readonly number[]): ScreenRect {
  const [scaleX, , , scaleY, translateX, translateY] = vpt;
  return {
    x: box.left * scaleX + translateX,
    y: box.top * scaleY + translateY,
    width: box.width * scaleX,
    height: box.height * scaleY,
  };
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

// Frame and chip for one marked object.
//
// The chip sits above the outline's top-left corner — **canvas-left in both locales**: the toolbar
// mirrors under RTL and the canvas deliberately does not (§12), so anchoring this to the reading
// direction would move the badge away from the object it labels.
//
// Two placements are forced, and both are the common case rather than a corner:
//
// * **Flip below the top edge.** A new object is created near the top of its panel and side prints
//   run down from there, so an unflipped chip would be off the top of the element for most of the
//   objects that have one.
// * **Clamp into the element.** A pinch can put the object's corner outside the visible canvas
//   while its body is still on screen; a chip drawn at that corner is simply not visible.
export function badgeLayout(
  box: Box,
  vpt: readonly number[],
  viewport: { width: number; height: number },
  labelWidth: number,
): BadgeLayout {
  const outline = toScreen(box, vpt);
  const chipWidth = labelWidth + BADGE_CHIP_PAD_X * 2;

  const above = outline.y - BADGE_CHIP_HEIGHT - CHIP_GAP;
  // Inside the object's own top when there is no room above it — never further down than that, so
  // the chip cannot drift onto a neighbouring object and label the wrong box.
  const chipY = above >= 0 ? above : outline.y + CHIP_GAP;

  const chip: ScreenRect = {
    x: clamp(outline.x, 0, Math.max(0, viewport.width - chipWidth)),
    y: clamp(chipY, 0, Math.max(0, viewport.height - BADGE_CHIP_HEIGHT)),
    width: chipWidth,
    height: BADGE_CHIP_HEIGHT,
  };

  return {
    outline,
    chip,
    label: { x: chip.x + BADGE_CHIP_PAD_X, y: chip.y + BADGE_CHIP_HEIGHT / 2 },
  };
}
