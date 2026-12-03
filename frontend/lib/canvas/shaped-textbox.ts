// Whole-run text measurement for Fabric (SPEC §5.8 item 5, ADR-001).
//
// **The bug this exists to fix.** Fabric renders an unstyled, `charSpacing`-0 line through its
// `_renderChars` "shortCut" branch — one `fillText` over the whole line — so the browser shapes
// Arabic correctly on screen. But Fabric *measures* by summing per-character widths out of its
// `charWidthsCache`, one isolated glyph at a time. Arabic contextual forms and ligatures make the
// shaped run narrower than the sum of its isolated glyphs (ADR-001 measured ~+8.7 % in a browser),
// so every consumer of that sum is wrong by that margin:
//
//   * `Textbox#_wrapLine` wraps early — the reported symptom, one more letter tipping a line that
//     visibly still has room;
//   * `Text#getLineWidth` over-reports, so `_getLineLeftOffset` mis-places right/centre-aligned
//     lines and `calcTextWidth` over-sizes the box;
//   * `__charBounds[i].left` drifts, so the caret, the selection rectangles and pointer
//     hit-testing all land progressively further from the glyph they name.
//
// **The fix.** For any line containing Arabic-script code points, measure the run as a unit with
// the native 2D context — the same engine that will paint it — instead of char by char. The single
// override that matters is `_measureLine`: it populates `__charBounds`, and every item above reads
// either those bounds or the width it returns, so fixing it fixes wrapping, alignment, the caret
// and hit-testing together. `getLineWidth`, `_measureWord` and `_wrapLine` are overridden as well,
// for the wrapping paths that ask for a width *before* char bounds exist.
//
// **Latin is untouched.** Non-Arabic lines fall straight through to `super`, so existing wrap
// points, caret geometry and snapshots do not move. Latin does not ligate, so the per-character sum
// and the whole-run measure agree anyway; the point is to change nothing that already works.
//
// **Why native and not harfbuzz.** In the browser, `ctx.measureText` *is* the shaper that will draw
// the text, so it is exact by construction — a shaping library would add a large bundle for a
// second opinion about the first one. The `TextShaper` seam stays the escalation path if the
// ADR-001 cross-browser item ever forces it.
//
// **This module exports a factory, not a bound class.** `fabric`'s package exports map the `node`
// condition to `null`, so a module that imported the browser build could not be unit-tested; the
// factory takes the base class, letting the editor pass `fabric`'s `Textbox` and the tests pass
// `fabric/node`'s. It also keeps the subclass out of the import-time prototype patching the
// constraints rule out — nothing here mutates Fabric until someone calls `createShapedTextbox`.

import { cssFont, isArabic, type TextDirection } from "../arabic";

// One entry of `Text#__charBounds`. Only the fields the measurement path writes are named; Fabric
// adds `renderLeft`/`renderTop`/`angle` for text-on-path, which shaped measurement refuses to run
// on (see `shapingSafe` below).
export interface GraphemeBox {
  width: number;
  left: number;
  height: number;
  kernedWidth: number;
  deltaY: number;
}

// The word/width table `Textbox#getGraphemeDataForRender` builds and `_wrapLine` consumes. With
// `splitByGrapheme` each "word" is a single grapheme, which is why overriding `_measureWord` alone
// cannot fix Arabic wrapping: it would be asked to measure one isolated letter at a time, which is
// the very thing that reports too wide.
export interface GraphemeData {
  wordsData: { word: string[]; width: number }[][];
  largestWordWidth: number;
}

// The members of `fabric.Textbox` the subclass reads or overrides. Declared structurally so the
// factory can accept either the browser or the node build without importing either.
export interface FabricTextboxLike {
  text: string;
  fontSize: number;
  fontFamily: string;
  fontWeight: string | number;
  fontStyle: string;
  direction: string;
  textAlign: string;
  charSpacing: number;
  splitByGrapheme: boolean;
  dynamicMinWidth: number;
  path?: unknown;
  /** Fabric's fixed measuring size (400 in v6.9.1); metrics are taken here and scaled. */
  CACHE_FONT_SIZE: number;
  _textLines: string[][];
  __charBounds: GraphemeBox[][];
  __lineWidths: number[];
  isEmptyStyles(lineIndex?: number): boolean;
  graphemeSplit(value: string): string[];
  _getWidthOfCharSpacing(): number;
  _measureLine(lineIndex: number): { width: number; numOfSpaces: number };
  _measureWord(word: string[], lineIndex: number, charOffset?: number): number;
  getLineWidth(lineIndex: number): number;
  _wrapLine(
    lineIndex: number,
    desiredWidth: number,
    data: GraphemeData,
    reservedSpace?: number,
  ): string[][];
}

// ---------------------------------------------------------------------------------------------
// The measurement cache
// ---------------------------------------------------------------------------------------------

// Advances are memoized per (font shorthand, direction, string) because wrapping measures every
// prefix of a line and a keystroke re-measures the whole line: without this, typing an N-character
// name costs O(N^2) `measureText` calls. Values are stored at `CACHE_FONT_SIZE` and scaled at use,
// so changing the font size does not evict anything — the same reason Fabric caches that way.
const runCache = new Map<string, number>();

// A plain size cap rather than an LRU: the working set is the prefixes of the few strings being
// edited, so entries go stale in bulk (a font load, a new design) rather than one at a time, and a
// clear is both cheaper and easier to reason about than eviction bookkeeping.
const RUN_CACHE_LIMIT = 4096;

// A single offscreen context for shaped measurement, separate from the one `lib/arabic.ts` shares.
// Kept private so nothing else can leave `direction` or `font` on it between calls.
let shapingContext: CanvasRenderingContext2D | null | undefined;

function shapingMeasurementContext(): CanvasRenderingContext2D | null {
  if (shapingContext !== undefined) return shapingContext;
  shapingContext =
    typeof document === "undefined" ? null : document.createElement("canvas").getContext("2d");
  return shapingContext;
}

// Injection point for the tests, which run under `environment: "node"` and have no `document` but
// do have node-canvas. Production never calls this; the browser path creates its own context above.
export function setShapingMeasurementContext(ctx: CanvasRenderingContext2D | null): void {
  shapingContext = ctx;
  runCache.clear();
}

// Drop every memoized advance. **Must be called after a web font finishes loading**: anything
// measured before the pinned face was registered was measured against a substitute, and §5.8-6
// makes the shipped binary the metric. Pairs with Fabric's own `cache.clearFontCache()`, which
// clears the per-character half of the same problem.
export function invalidateShapedRuns(): void {
  runCache.clear();
}

// Advance width of `text` at `CACHE_FONT_SIZE`, memoized. `direction` is part of the key because a
// mixed Arabic/Latin/digit run is reordered by the bidi algorithm before it is measured.
function cachedAdvance(text: string, fontDeclaration: string, direction: TextDirection): number {
  const key = `${fontDeclaration} ${direction} ${text}`;
  const hit = runCache.get(key);
  if (hit !== undefined) return hit;
  const context = shapingMeasurementContext();
  if (!context) return 0;
  context.direction = direction;
  context.font = fontDeclaration;
  const advance = context.measureText(text).width;
  if (runCache.size >= RUN_CACHE_LIMIT) runCache.clear();
  runCache.set(key, advance);
  return advance;
}

// ---------------------------------------------------------------------------------------------
// The subclass
// ---------------------------------------------------------------------------------------------

// Reported once per object, not per keystroke: a violated constraint re-triggers on every measure.
const warned = new WeakSet<object>();

// A mixin base has to be constructible with unknown arguments — `Textbox`'s own constructor takes
// `(text, options)` and TypeScript will not let a generic base be extended without it. The shape
// that actually matters is pinned by the `FabricTextboxLike` bound on the factory below.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Constructor<T> = new (...args: any[]) => T;

export function createShapedTextbox<TBase extends Constructor<FabricTextboxLike>>(Base: TBase) {
  return class ShapedTextbox extends Base {
    // Whether any per-character style range exists, asked without Fabric's line machinery.
    //
    // `isEmptyStyles(lineIndex)` cannot be used here: `Textbox` overrides it to go through
    // `_styleMap` and `_textLines`, and the wrapping path calls into measurement *while building
    // those* — `getGraphemeDataForRender` runs inside `_splitTextIntoLines`, before either exists,
    // and the override throws on the undefined map. Reading `styles` directly also gives the
    // stricter answer this needs: §5.8-1 requires the object be uniformly styled, so a style range
    // anywhere disables shaping for the whole object rather than for one line of it.
    private hasCharacterStyles(): boolean {
      const styles = (this as { styles?: Record<string, Record<string, unknown>> }).styles;
      if (!styles) return false;
      return Object.values(styles).some((line) => !!line && Object.keys(line).length > 0);
    }

    // Whether this object's configuration is one the browser shapes as a single run — the exact
    // condition `_renderChars` uses for its one-`fillText` shortCut. If the object is *not* in that
    // branch, Fabric paints it glyph by glyph, per-glyph measurement is then the correct measure,
    // and shaped measurement would disagree with what is actually on screen.
    //
    // §5.8 items 1-4 forbid all three of these on Arabic text anyway (`charSpacing` must be 0, no
    // per-character style ranges, no text-on-path — each one breaks shaping). The UI already hides
    // the controls and `StoleCanvas#enforceArabic` re-asserts them on every edit; this is the last
    // line of that defence, and it degrades to Fabric's behaviour rather than throwing, so a
    // resumed design carrying a stale property still opens.
    private shapingSafe(): boolean {
      const safe = this.charSpacing === 0 && !this.path && !this.hasCharacterStyles();
      if (!safe && process.env.NODE_ENV !== "production" && !warned.has(this)) {
        warned.add(this);
        console.error(
          "[ShapedTextbox] Arabic text with charSpacing, per-character styles or a path: " +
            "shaping is disabled and the text will measure and render wrong (SPEC §5.8 items 1-4). " +
            "Do not reintroduce these on Arabic text.",
        );
      }
      return safe;
    }

    // The direction the run is shaped in, narrowed to what `ctx.direction` accepts.
    private runDirection(): TextDirection {
      return this.direction === "rtl" ? "rtl" : "ltr";
    }

    // The exact font shorthand Fabric measures with — `fontStyle fontWeight <CACHE_FONT_SIZE>px
    // "family"`. Rebuilt here rather than borrowed from `_getFontDeclaration` so the cache key does
    // not depend on a private method's formatting, but deliberately the same string, so the shaped
    // and per-character paths never disagree about which face they asked for.
    private cacheFontDeclaration(): string {
      return cssFont({
        family: this.fontFamily,
        sizePx: this.CACHE_FONT_SIZE,
        weight: this.fontWeight,
        style: this.fontStyle,
      });
    }

    // `text`'s advance in the object's own units. Measured at `CACHE_FONT_SIZE` and scaled by
    // `fontSize / CACHE_FONT_SIZE` — mirroring Fabric's `fontMultiplier` — so a shaped width and a
    // per-character width are always expressed on the same scale.
    private shapedWidth(text: string): number {
      if (!text) return 0;
      const advance = cachedAdvance(text, this.cacheFontDeclaration(), this.runDirection());
      return (advance * this.fontSize) / this.CACHE_FONT_SIZE;
    }

    // Whether this line should be measured as a shaped run rather than glyph by glyph.
    private shapeLine(text: string): boolean {
      return isArabic(text) && this.shapingSafe();
    }

    // Measure a line as one shaped run, deriving per-character bounds from the advance of each
    // prefix (`text.slice(0, i)`) rather than from summed isolated glyphs.
    //
    // The total is exact — it is one measurement of the whole run, the same call the browser will
    // make to paint it. The interior offsets are an approximation, because a prefix's last letter
    // is shaped in its final form where the full run would give it a medial one; that is the
    // unavoidable cost of not linking a shaping library, and it is a far smaller error than the
    // isolated-glyph sum it replaces. Prefixes are clamped monotonic so a shorter prefix can never
    // measure wider than a longer one and hand a consumer a negative width.
    override _measureLine(lineIndex: number): { width: number; numOfSpaces: number } {
      const line = this._textLines[lineIndex];
      const text = line.join("");
      if (!this.shapeLine(text)) return super._measureLine(lineIndex);

      const bounds: GraphemeBox[] = new Array(line.length + 1);
      this.__charBounds[lineIndex] = bounds;

      let prefix = "";
      let previousLeft = 0;
      for (let i = 0; i < line.length; i++) {
        prefix += line[i];
        const left = previousLeft;
        const right = Math.max(this.shapedWidth(prefix), left);
        bounds[i] = {
          left,
          width: right - left,
          kernedWidth: right - left,
          height: this.fontSize,
          deltaY: 0,
        };
        previousLeft = right;
      }
      // Fabric appends a zero-width bound past the last character so interactive cursor handling
      // has somewhere to sit at the end of the line.
      bounds[line.length] = {
        left: previousLeft,
        width: 0,
        kernedWidth: 0,
        height: this.fontSize,
        deltaY: 0,
      };

      // `numOfSpaces` only feeds `enlargeSpaces` for justified text, which §5.8-3 forbids on
      // Arabic — and Fabric's own `_measureLine` returns 0 here unconditionally.
      return { width: previousLeft, numOfSpaces: 0 };
    }

    // `getLineWidth` is deliberately **not** overridden, and that is load-bearing.
    //
    // An override that answered from one whole-run measurement would be faster — it would skip the
    // per-prefix table `_measureLine` builds — but `getLineWidth` is the *only* thing that ever
    // populates `__charBounds`: nothing else calls `measureLine`. Short-circuiting it leaves the
    // char bounds empty, and `IText#__getCursorBoundariesOffsets` reads them behind a `bound &&`
    // guard, so the caret silently collapses to the start of the line instead of throwing. Letting
    // it fall through to `super` — which calls the overridden `_measureLine` — returns exactly the
    // same shaped width *and* leaves the caret geometry built. The cost is only paid once per line
    // because Fabric memoizes the result in `__lineWidths`, and the prefix measurements behind it
    // are memoized here too.
    //
    // Nothing in the wrapping path calls it, so this costs wrapping nothing: `_wrapText` goes
    // through `getGraphemeDataForRender` -> `_measureWord` and `_wrapLine`, both overridden below.

    // One word, measured as a run. This is the word-wrap path (`splitByGrapheme: false`) and the
    // measure of the inter-word space; with `splitByGrapheme: true` Fabric calls it per grapheme,
    // where it correctly returns the isolated form's width and `_wrapLine` below does the real work.
    override _measureWord(word: string[], lineIndex: number, charOffset = 0): number {
      const text = word.join("");
      if (!this.shapeLine(text)) return super._measureWord(word, lineIndex, charOffset);
      return this.shapedWidth(text);
    }

    // Greedy wrap driven by the shaped width of the line *as built so far*.
    //
    // Fabric's own `_wrapLine` sums the pre-measured per-token widths from `GraphemeData`. Under
    // `splitByGrapheme` — which is how Arabic is laid out here, since Arabic words are not split on
    // spaces the way `wordSplit` assumes — those tokens are single letters in isolated form, so the
    // running total overshoots and the line breaks while it still visibly fits. Re-measuring the
    // candidate line as a whole run at each step is what makes the break land where the ink does.
    //
    // The `dynamicMinWidth` bookkeeping mirrors super's exactly: `initDimensions` reads it to push
    // a too-narrow box back out, so a subclass that skipped it would silently change box sizing.
    override _wrapLine(
      lineIndex: number,
      desiredWidth: number,
      data: GraphemeData,
      reservedSpace = 0,
    ): string[][] {
      const words = data.wordsData[lineIndex];
      const infix = this.splitByGrapheme ? "" : " ";
      const joined = words.map((entry) => entry.word.join("")).join(infix);
      if (!this.shapeLine(joined)) {
        return super._wrapLine(lineIndex, desiredWidth, data, reservedSpace);
      }

      const additionalSpace = this._getWidthOfCharSpacing();
      const maxWidth = Math.max(
        desiredWidth - reservedSpace,
        data.largestWordWidth,
        this.dynamicMinWidth,
      );

      const lines: string[][] = [];
      let line: string[] = [];
      let lineText = "";
      for (const { word } of words) {
        const text = word.join("");
        const candidate = line.length ? lineText + infix + text : text;
        // `line.length` guards the first token: a single word wider than the box has nowhere to go
        // and must stay on its own line rather than producing an empty one.
        if (line.length && this.shapedWidth(candidate) > maxWidth) {
          lines.push(line);
          line = [...word];
          lineText = text;
          continue;
        }
        if (line.length && infix) line.push(infix);
        line.push(...word);
        lineText = candidate;
      }
      if (words.length) lines.push(line);

      if (data.largestWordWidth + reservedSpace > this.dynamicMinWidth) {
        this.dynamicMinWidth = data.largestWordWidth - additionalSpace + reservedSpace;
      }
      return lines;
    }
  };
}

// The concrete subclass type, for callers that need to name it.
export type ShapedTextboxClass<TBase extends Constructor<FabricTextboxLike>> = ReturnType<
  typeof createShapedTextbox<TBase>
>;
