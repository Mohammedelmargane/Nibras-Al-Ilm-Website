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
  const context = ctx ?? measurementContext();
  if (!context) return 0;
  context.font = cssFont(font);
  return context.measureText(text).width;
}
