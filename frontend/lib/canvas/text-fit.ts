// How wide should an auto-fitting text box be? (SPEC §5.7, §5.8-5, ADR-001.)
//
// Two different widths exist for the same line of text, and confusing them is what made the box
// wrong twice:
//
//   * **shaped** — one `ctx.measureText` over the whole string. This is what the browser actually
//     paints, because Fabric renders an unstyled, `charSpacing`-0 line through its `shortCut` branch
//     as a single `fillText` (the ADR-001 fast path §5.8 keeps text in).
//   * **fabric** — the sum of Fabric's per-character measurements. This is what Fabric *wraps* by,
//     and for Arabic it disagrees with the shaped width because isolated glyphs do not ligate.
//
// The box should hug the shaped width, since that is the ink the customer sees. But shrinking below
// the fabric width has two consequences that must be handled by the caller, and are reported here:
// Fabric would soft-wrap the line, and `_getLineLeftOffset` positions a line by
// `width - fabricWidth`, which only stays correct where that offset collapses to zero.
//
// Kept pure and Fabric-free so it is unit-testable off-DOM (CONVENTIONS §Frontend tests).

export interface FitInputs {
  // Whole-string measure of the widest logical line — the painted width.
  shapedWidth: number;
  // Fabric's per-character sum for the same line — the width it wraps by.
  fabricWidth: number;
  // The print area's width in the object's local units (platen ÷ scaleX).
  maxWidth: number;
  // Floor, so an empty box still has somewhere to put the caret.
  minWidth: number;
  // Padding so the caret and final glyph are not clipped, and a rounding difference cannot
  // re-trigger a wrap.
  slack: number;
  // Whether this object's direction/alignment tolerate a box narrower than `fabricWidth`.
  hugSafe: boolean;
}

export interface FitResult {
  // The width to set on the box, in local units.
  width: number;
  // Whether Fabric's own wrapping must stay enabled. When false the caller must bypass the wrap
  // pass, or Fabric will wrap the line inside a box deliberately narrower than its own measure.
  softWrap: boolean;
}

// Whether the box may be narrower than Fabric's own line width without misplacing the text.
//
// Fabric's `_getLineLeftOffset` returns `width - fabricWidth` for right-aligned text and half that
// for centred text, so when the two widths disagree the offset is only harmless where it collapses
// to zero. In the dist's rtl branch, `rtl` + `right` sets it to exactly 0. For ltr the two measures
// agree anyway (Latin does not ligate), so any alignment is fine. **rtl + left/center would shift
// the text out of its own box**, so those keep Fabric's measure and its (slightly wide) box.
export function canHugShapedInk(direction: string | undefined, textAlign: string | undefined) {
  return direction !== "rtl" || textAlign === "right";
}

// The width to give an auto-fitting box, and whether Fabric may still wrap inside it.
export function fitBoxWidth({
  shapedWidth,
  fabricWidth,
  maxWidth,
  minWidth,
  slack,
  hugSafe,
}: FitInputs): FitResult {
  const hugged = shapedWidth + slack;
  // Hug the painted ink when it fits the platen and the alignment tolerates it. Note this also
  // covers `shapedWidth > fabricWidth` (some faces measure wider as a whole string than
  // per-character): the box is then wider than Fabric's measure, so it would not have wrapped
  // anyway, and disabling the wrap pass changes nothing.
  if (shapedWidth > 0 && hugged <= maxWidth && hugSafe) {
    return { width: Math.max(hugged, minWidth), softWrap: false };
  }
  // Otherwise the box lives on Fabric's terms: the text is too long for the platen and genuinely
  // must wrap, or the alignment would misplace a narrower box.
  return {
    width: Math.min(Math.max(fabricWidth + slack, minWidth), maxWidth),
    softWrap: true,
  };
}
