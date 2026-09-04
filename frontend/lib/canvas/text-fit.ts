// How wide should an auto-fitting text box be, and how much room does it actually have?
// (SPEC §5.4, §5.7, §5.8-5, ADR-001.)
//
// **This module used to arbitrate between two different widths for the same line** — the shaped
// width the browser paints and the (inflated) per-character sum Fabric wrapped by — and hand the
// caller a flag saying whether Fabric's wrap pass had to be bypassed. `ShapedTextbox` removes that
// divergence at its source: Fabric now measures Arabic as a whole run, so `getLineWidth()` *is* the
// painted advance, wrapping happens where the ink does, and `_getLineLeftOffset` places every
// alignment correctly. The arbitration, and the `rtl` + left/centre carve-out it needed, are gone.
//
// What remains is the part that was always geometry rather than measurement: the box's width, and
// **how much run length the platen actually offers at the angle the text sits at** — the bug that
// survived the measurement fix. A stole platen is a tall narrow strip (the seeded stoles are
// 250 x 1600 mm) and a side print is rotated 90 degrees, so capping a rotated box at the platen's
// *width* limits it to 250 mm of a 1600 mm run and wraps it six times too early.
//
// Kept pure and Fabric-free so it is unit-testable off-DOM (CONVENTIONS §Frontend tests).

// The floor and the padding every auto-fit uses, in millimetres.
//
// They live here rather than in the editor because they are **inputs to a shared computation, not
// editor chrome**: `app/core/textfit.py` re-derives the same box width server-side when it bakes a
// graduate's name into a derived canvas (§7, phase-6 T16), and the two tiers have to agree on the
// numbers or the box the customer drew and the box the press wraps against are different widths.
// Same "one definition" discipline as `MAX_CURVATURE` and `core/arabic` ⇄ `lib/arabic.ts`.
//
// Not `Setting` rows (Rule 4): neither is a business rule the shop would ever configure. One is the
// width of a caret and the other is a floor so an empty box remains clickable.
export const MIN_TEXT_BOX_MM = 20;
export const CARET_SLACK_MM = 2;

// Fabric's own layout constants, read off the pinned fabric@6.9.1 build rather than guessed:
// `_fontSizeMult` (`textDefaultValues`) is both the multiplier between `fontSize` and a line's box
// height and the distance from a line's top to its alphabetic baseline (`_renderTextCommon` +
// `getHeightOfLineImpl`), and 1.16 is the default `lineHeight`.
//
// Exported and mirrored in `app/core/textfit.py` for the same reason the two above are: they are
// inputs to `crossAxisBand`, which both tiers compute, and the parity is asserted by
// `backend/tests/test_textfit.py` reading this source.
export const FABRIC_FONT_SIZE_MULT = 1.13;
export const FABRIC_DEFAULT_LINE_HEIGHT = 1.16;

// Where a text object's ink sits **across** its run, in the object's own local millimetres before
// `scaleY` — measured from its `top` pivot, y-down. `top` may be negative: that is ink *above* the
// pivot, and it is real.
export interface CrossAxisBand {
  top: number;
  bottom: number;
}

// The band `render/scene.py` will actually ink, mirrored here so the editor clamps the same box the
// press will print. Twin of `cross_axis_band` in `app/core/textfit.py`.
//
// **This is the phase-7 T1 fix.** The editor used to reserve `max(fabricHeight, ascent + descent)`
// measured *downward from the pivot* — local y in `[0, ascent + descent]`. The renderer puts the
// first baseline at `fontSize * 1.13` and inks from `baseline - ascent` to `baseline + descent`:
// the same height, offset by `fontSize * 1.13 - ascent`. For the seeded Amiri at 50 mm that offset
// is +0.30 mm, and a side print is turned 90 degrees, so it is 0.30 mm of *canvas x* — enough for
// the deepest glyph of a graduate's name to land off the platen, `panel_of` to answer null and the
// renderer to emit no cut file for that stole. For Cairo the offset is -8.65 mm, ink above the
// pivot, which the old model got wrong in the other direction.
//
// `ascentMm`/`descentMm` are the **face's** maxima at this size — `measureRunMetrics().ascent` and
// `.descent`, which are `fontBoundingBoxAscent`/`Descent` — not this string's ink. A box sized to
// only the glyphs currently typed would move under the next keystroke, and the SPEC 5.4 clamp has
// to hold for the tashkeel and descenders the string does not carry yet.
//
// `bottom` stacks `lineCount` lines on the renderer's own advance; `top` does not depend on the
// count, because the first line's ascender is the highest ink whatever follows it.
export function crossAxisBand({
  fontSizeMm,
  lineHeight = FABRIC_DEFAULT_LINE_HEIGHT,
  lineCount = 1,
  ascentMm,
  descentMm,
}: {
  fontSizeMm: number;
  lineHeight?: number;
  lineCount?: number;
  ascentMm: number;
  descentMm: number;
}): CrossAxisBand {
  const firstBaseline = fontSizeMm * FABRIC_FONT_SIZE_MULT;
  const lineAdvance = firstBaseline * lineHeight;
  const lastBaseline = Math.max(0, Math.trunc(lineCount) - 1) * lineAdvance + firstBaseline;
  return { top: firstBaseline - ascentMm, bottom: lastBaseline + descentMm };
}

export interface FitInputs {
  // The widest logical line, as Fabric now measures it — the painted advance.
  lineWidth: number;
  // The usable run length in the object's local units: `platenRunLength(...) / scaleX`.
  maxWidth: number;
  // Floor, so an empty box still has somewhere to put the caret.
  minWidth: number;
  // Padding so the caret and final glyph are not clipped, and a rounding difference cannot
  // re-trigger a wrap.
  slack: number;
}

// The longest run of text, in mm, that fits inside a `widthMm` x `heightMm` print area when the
// text baseline is turned `angleDeg` from horizontal.
//
// A rotated text box of length `L` and cross-axis height `h` occupies
// `L*|cos| + h*|sin|` horizontally and `L*|sin| + h*|cos|` vertically, so both must fit:
//
//     L <= (widthMm  - h*|sin|) / |cos|
//     L <= (heightMm - h*|cos|) / |sin|
//
// Either denominator is zero at an axis-aligned angle, which is the degenerate case where that axis
// imposes no limit at all — hence `Infinity` rather than a guard clause, so `Math.min` picks the
// other one. At 0 or 180 degrees this is the platen width; at 90 or 270 it is the platen height,
// which is the whole point.
//
// `heightMm` is the platen's *long* axis for a stole, so this is deliberately not "width" — the
// caller passes the print area as it is and the angle decides which axis bounds the run.
export function platenRunLength(
  widthMm: number,
  heightMm: number,
  angleDeg: number,
  crossAxisMm = 0,
): number {
  const radians = (angleDeg * Math.PI) / 180;
  const cos = Math.abs(Math.cos(radians));
  const sin = Math.abs(Math.sin(radians));
  // Rounded away from the axis-aligned cases: `Math.cos(Math.PI / 2)` is 6.1e-17, not 0, which would
  // otherwise make a 90-degree box's horizontal limit a finite but astronomical number instead of
  // no limit. The threshold is far below any angle a user can express through the 1-degree control.
  const EPSILON = 1e-9;
  const horizontal = cos < EPSILON ? Infinity : (widthMm - crossAxisMm * sin) / cos;
  const vertical = sin < EPSILON ? Infinity : (heightMm - crossAxisMm * cos) / sin;
  // A cross-axis taller than the platen makes both terms negative; the caller's `minWidth` floor is
  // what keeps the box usable, and the §5.4 bounds clamp is what refuses to let it be submitted.
  return Math.max(0, Math.min(horizontal, vertical));
}

// The width to give an auto-fitting box: hug the line, floored at `minWidth` and capped at the run
// length the platen offers. At the cap the text genuinely no longer fits on one line, and Fabric's
// own wrapping — now measuring the same shaped widths this does — takes over and breaks it where
// the ink runs out.
export function fitBoxWidth({ lineWidth, maxWidth, minWidth, slack }: FitInputs): number {
  const hugged = lineWidth > 0 ? lineWidth + slack : minWidth;
  return Math.min(Math.max(hugged, minWidth), Math.max(maxWidth, minWidth));
}
