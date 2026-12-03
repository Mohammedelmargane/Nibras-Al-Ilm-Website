// Shared Arabic-script utilities for the configurator (SPEC §5.8 items 5 & 7, ADR-001).
//
// `isArabic` is the **frontend twin** of `backend/app/core/arabic.py`: the UI gating (§5.8 items
// 1–4 — uniform styling, charSpacing 0, no justify, no curve) and the server-side validator MUST
// agree on *when* the constraints apply, so §5.8 item 7 mandates one detection function, "not an
// inline regex repeated in five places." The block list below is copied verbatim from the backend
// (same inclusive code-point ranges); parity is by construction — change one, change the other.
//
// `measureArabicText` is §5.8 item 5: Fabric's pairwise bounding box mis-measures ligatures
// (`الله` reports ~+8.7% wider than it renders — ADR-001), so centring, auto-fit and print-area
// bounds must measure the **whole string** in one native `ctx.measureText` call, letting the
// browser shape it as a unit. Rule 1 still holds: this measures a working preview, never a print
// file — the authoritative bounds are recomputed server-side with harfbuzz (§13.1).

// (first, last) inclusive code-point ranges of the Arabic script blocks — the exact set the
// backend declares in `_ARABIC_BLOCKS`. Kept as integer pairs so the source carries no literal
// glyphs and the two tiers can be diffed against each other.
const ARABIC_BLOCKS: ReadonlyArray<readonly [number, number]> = [
  [0x0600, 0x06ff], // Arabic
  [0x0750, 0x077f], // Arabic Supplement
  [0x08a0, 0x08ff], // Arabic Extended-A
  [0xfb50, 0xfdff], // Arabic Presentation Forms-A
  [0xfe70, 0xfeff], // Arabic Presentation Forms-B
];

const ARABIC_PATTERN = new RegExp(
  "[" + ARABIC_BLOCKS.map(([lo, hi]) => `\\u{${lo.toString(16)}}-\\u{${hi.toString(16)}}`).join("") + "]",
  "u",
);

// Whether `text` contains any Arabic-script character (SPEC §5.8 item 7). Latin, digits (Western
// or Arabic-Indic sit outside these blocks in the number ranges the app formats) and punctuation
// alone return false — matching the backend `contains_arabic`.
export function isArabic(text: string): boolean {
  return ARABIC_PATTERN.test(text);
}

// The font a string is measured/rendered at. Mirrors the fields a `fabric.Textbox` exposes that
// affect metrics; weight/style default to normal for a plain textbox in the ADR-001 fast path.
export type TextFont = {
  family: string;
  sizePx: number;
  weight?: string | number;
  style?: string;
};

// A CSS `font` shorthand for `CanvasRenderingContext2D.font`. The family is quoted so multi-word
// `DesignFont.family_name` values resolve.
export function cssFont({ family, sizePx, weight = "normal", style = "normal" }: TextFont): string {
  return `${style} ${weight} ${sizePx}px "${family}"`;
}

// A single offscreen 2D context, created lazily and reused for every measurement. Never touched on
// the server (SSR): `document` is absent there and the getter returns null.
let sharedContext: CanvasRenderingContext2D | null | undefined;

function measurementContext(): CanvasRenderingContext2D | null {
  if (sharedContext !== undefined) return sharedContext;
  sharedContext =
    typeof document === "undefined"
      ? null
      : document.createElement("canvas").getContext("2d");
  return sharedContext;
}

// Rendered ink width (px) of the whole string at `font`, measured in one native `ctx.measureText`
// call (SPEC §5.8 item 5) — never the sum of per-glyph widths, which is what makes Fabric's box
// wrong for Arabic ligatures. A caller may pass its own `ctx` (e.g. Fabric's) to avoid the shared
// canvas. Returns 0 when there is no canvas (SSR); callers gate on a real browser before using it
// for layout.
export function measureArabicText(
  text: string,
  font: TextFont,
  ctx?: CanvasRenderingContext2D,
): number {
  // Delegated so there is exactly one `measureText` call site (§5.8-7's "not an inline regex
  // repeated in five places", applied to measurement). The shared context is long-lived, so
  // `measureRunMetrics` always writes `direction` rather than inheriting whatever the last caller
  // left on it — advance width is direction-invariant for a single-script run, but not for a mixed
  // one, and a measurement that depends on call order is a bug waiting for a mixed string.
  return measureRunMetrics(text, font, "ltr", ctx).advance;
}

// The direction a run is measured in. Mirrors `fabric.Text#direction`; `ctx.direction` changes how
// the browser applies the bidi algorithm to a mixed run, which matters for the ink box (§5.8-5).
export type TextDirection = "ltr" | "rtl";

// Everything one native `measureText` call knows about a whole shaped run.
//
// **`advance` is the layout width and `ink*` is the painted width, and they are not the same
// number.** `advance` is the pen movement — it includes the leading/trailing side bearings, so it is
// what wrapping, line width and caret arithmetic must use (wrapping on the ink box would clip the
// bearings off the last glyph). `inkLeft`/`inkRight` are the actual painted extents either side of
// the origin, which is what a pixel scan of the rendered run measures. The acceptance test compares
// the pixel scan against the ink box and only bounds `advance` by it.
//
// `ascent`/`descent` are the **font**'s bounding box, not this string's: the face's own maximum
// extents, so a box sized from them has room for tashkeel and descenders the current string happens
// not to contain (§5.8, step 8).
export type RunMetrics = {
  advance: number;
  inkLeft: number;
  inkRight: number;
  ascent: number;
  descent: number;
};

// Measure a whole run in one native call, letting the browser shape it as a unit (§5.8 item 5).
// Never the sum of per-glyph widths — that is precisely what makes Fabric's box wrong for Arabic.
// Returns all-zero metrics when there is no canvas (SSR); callers gate on a real browser.
export function measureRunMetrics(
  text: string,
  font: TextFont,
  direction: TextDirection = "ltr",
  ctx?: CanvasRenderingContext2D,
): RunMetrics {
  const context = ctx ?? measurementContext();
  if (!context) return { advance: 0, inkLeft: 0, inkRight: 0, ascent: 0, descent: 0 };
  context.direction = direction;
  context.font = cssFont(font);
  const m = context.measureText(text);
  return {
    advance: m.width,
    // `actualBoundingBoxLeft` grows *leftward* from the origin, so it is positive for ink that sits
    // left of the pen — which is the normal case under rtl. Both are optional in older engines.
    inkLeft: m.actualBoundingBoxLeft ?? 0,
    inkRight: m.actualBoundingBoxRight ?? 0,
    // Falls back to the em box when the engine does not report font metrics, so a caller sizing a
    // box from these never gets zero height.
    ascent: m.fontBoundingBoxAscent ?? font.sizePx * 0.8,
    descent: m.fontBoundingBoxDescent ?? font.sizePx * 0.2,
  };
}

// The painted width of a run: the ink box, ignoring side bearings. This is the number a pixel scan
// of the rendered glyphs reproduces, and it is deliberately *not* what layout uses.
export function runInkWidth(metrics: RunMetrics): number {
  return metrics.inkLeft + metrics.inkRight;
}
