import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import {
  createShapedTextbox,
  invalidateShapedRuns,
  setShapingMeasurementContext,
} from "./shaped-textbox";
import { fitBoxWidth, platenRunLength } from "./text-fit";

// The §5.8-5 measurement fix, driven against the **real** pinned `fabric@6.9.1` and a real canvas
// backend. The acceptance question — "is the width we measure the width we paint?" — is answered
// the only way it can be honestly answered: render the run, scan the pixels, compare.
//
// **What this can and cannot tell us.** node-canvas shapes through Pango/Cairo, not a browser
// engine, so the *size* of the isolated-glyph error is not the browser's (CONVENTIONS §Frontend
// tests; ADR-001 measured ~+8.7 % in a browser, and this environment shows ~+42 % on the string
// below). What transfers is everything mechanical: that per-character summing over-measures at all,
// that the override replaces it with the whole-run advance, that the advance matches the ink on
// screen, and that Latin comes out byte-identical to stock Fabric. Shaping fidelity across engines
// remains the open ADR-001 browser item.

type FabricModule = typeof import("fabric/node");
let fabric: FabricModule;
let ShapedTextbox: ReturnType<typeof createShapedTextbox<FabricModule["Textbox"]>>;

// The Cairo the editor ships (§5.8-6), converted woff2 -> ttf because node-canvas registers sfnt
// only (see `__fixtures__/README.md`). Pinned rather than left to `sans-serif`: the ink assertions
// depend on the face's side bearings, so on the system default they pass or fail by machine.
const FACE = "NibrasTestCairo";
const FACE_FILE = fileURLToPath(new URL("./__fixtures__/cairo.ttf", import.meta.url));

// Fabric depends on `canvas@^2` and gets its own nested copy beside our `canvas@^3`, and a font
// registered in one is unknown to the other. Resolve the copy Fabric paints with, so the face is
// registered there and measuring and painting go through the same engine.
const requireHere = createRequire(import.meta.url);
const { createCanvas, registerFont } = createRequire(requireHere.resolve("fabric/node"))(
  "canvas",
) as typeof import("canvas");

// The reported string — "information technology" — plus the three further characters the report
// says tipped it onto a second line.
const ARABIC = "تقنية معلومات";
const ARABIC_PLUS_3 = `${ARABIC} علم`;
// The sizes the tool offers, from `TextTool`'s MIN/MAX and the default a new object is created at.
const FONT_SIZES = [8, 20, 50, 120, 400];

beforeAll(async () => {
  registerFont(FACE_FILE, { family: FACE });
  fabric = await import("fabric/node");
  ShapedTextbox = createShapedTextbox(fabric.Textbox);
  // Production reads `document`, which vitest's node environment does not have. The subclass takes
  // its measuring context through this seam precisely so the real class can be exercised here.
  setShapingMeasurementContext(
    createCanvas(1, 1).getContext("2d") as unknown as CanvasRenderingContext2D,
  );
});

beforeEach(() => {
  // Each test measures on its own terms; a memo shared across them would hide a cache-key bug.
  invalidateShapedRuns();
  fabric.cache.clearFontCache();
});

// A standalone 2D context for reference measurements, independent of the one the subclass uses.
async function referenceContext() {
  return createCanvas(1, 1).getContext("2d");
}

// The whole-run advance the browser would move the pen by — the number the fix claims to produce.
async function wholeRunAdvance(text: string, fontFamily: string, fontSize: number) {
  const ctx = await referenceContext();
  ctx.font = `normal normal ${fontSize}px "${fontFamily}"`;
  return ctx.measureText(text).width;
}

// Fabric's own measure: the sum of isolated per-character widths. This is the bug, reproduced.
async function isolatedGlyphSum(text: string, fontFamily: string, fontSize: number) {
  const ctx = await referenceContext();
  ctx.font = `normal normal ${fontSize}px "${fontFamily}"`;
  let sum = 0;
  for (const char of text) sum += ctx.measureText(char).width;
  return sum;
}

// Render an object and scan the rendered pixels for the painted ink's horizontal extent. This is
// the ground truth the acceptance criterion is written against: whatever the object *says* it is,
// this is how wide it came out.
function renderedInkWidth(object: InstanceType<FabricModule["Textbox"]>): number {
  // The node build accepts no element and creates its own backing canvas; the browser type it
  // shares does not describe that overload.
  const canvas = new fabric.StaticCanvas(undefined, {
    width: 4000,
    height: 1200,
    backgroundColor: "#ffffff",
  });
  object.set({ left: 100, top: 100, fill: "#000000" });
  canvas.add(object);
  canvas.renderAll();
  const node = canvas.getNodeCanvas();
  const { data } = node.getContext("2d").getImageData(0, 0, node.width, node.height);
  let min = Infinity;
  let max = -Infinity;
  for (let y = 0; y < node.height; y++) {
    for (let x = 0; x < node.width; x++) {
      // Anything meaningfully darker than the white ground counts as ink; anti-aliased edges at
      // the very fringe are excluded on both sides equally, so the extent is not biased.
      if (data[(y * node.width + x) * 4] < 128) {
        if (x < min) min = x;
        if (x > max) max = x;
      }
    }
  }
  canvas.dispose();
  return max < min ? 0 : max - min + 1;
}

describe("the bug is real in this environment", () => {
  it("summing isolated glyphs over-measures a shaped Arabic run", async () => {
    // Not an assertion about the *size* of the error (engine-specific, and this is Pango), only
    // that per-character summing — what stock Fabric does — reports too wide. Were this to stop
    // holding, every test below would be measuring nothing.
    const summed = await isolatedGlyphSum(ARABIC, FACE, 400);
    const shaped = await wholeRunAdvance(ARABIC, FACE, 400);
    expect(summed).toBeGreaterThan(shaped * 1.02);
  });

  it("ShapedTextbox reports the shaped advance exactly, where stock Fabric only approximates it", async () => {
    const shaped = await wholeRunAdvance(ARABIC, FACE, 400);
    const options = { fontFamily: FACE, fontSize: 400, width: 9000 };
    const stock = new fabric.Textbox(ARABIC, options);
    const fixed = new ShapedTextbox(ARABIC, options);

    // Ours *is* the whole-run measurement, so this is equality, not closeness.
    expect(fixed.getLineWidth(0)).toBeCloseTo(shaped, 6);
    // Stock is an approximation and lands somewhere else. **The direction and size of its error is
    // engine-specific and is deliberately not asserted**: Fabric does not sum bare glyphs, it sums
    // *kerned couples* (`_measureChar` measures `prev + char` and subtracts), and Pango recovers
    // most of a two-character ligature that way — which is why this environment shows stock within
    // 0.05 % while a browser showed ~+8.7 % (ADR-001, CONVENTIONS §Frontend tests). A couple-wise
    // sum cannot recover a ligature spanning three or more glyphs, which is where browsers diverge.
    // What is engine-independent, and what this pins, is that stock is not the run measurement.
    expect(stock.getLineWidth(0)).not.toBe(fixed.getLineWidth(0));
  });
});

describe("measured width vs rendered ink", () => {
  // The acceptance criterion, at the sizes the tool offers. Note the two quantities are not the
  // same thing and are asserted separately: `getLineWidth()` is the **advance** (pen movement,
  // which is what layout must use, because wrapping on the ink box would clip the side bearings
  // off the last glyph), while the pixel scan measures the **ink**. They differ by the bearings.
  it.each(FONT_SIZES)("matches the painted ink at fontSize %i", (fontSize) => {
    const box = new ShapedTextbox(ARABIC, {
      fontFamily: FACE,
      fontSize,
      width: 3500,
      textAlign: "left",
      direction: "ltr",
    });
    const measured = box.getLineWidth(0);
    const ink = renderedInkWidth(box);

    // **The tolerance is the side bearings, and it was measured, not guessed.** The painted glyphs
    // sit inside their advance box — the first and last do not paint all the way to the pen
    // positions — which for this run and face is a steady ~1.6 % across every size here. That is
    // why the report's "~1px" cannot be asserted against `getLineWidth()` directly: an advance and
    // an ink box are different quantities by definition, and layout must use the advance or the
    // last glyph's bearing gets clipped off. What the assertion still catches is any measurement
    // that is not the shaped run: the naive per-glyph sum is 42 % out in this environment and
    // ~8.7 % out in a browser, both an order of magnitude past this band.
    const tolerance = measured * 0.02 + 1;
    expect(Math.abs(measured - ink)).toBeLessThanOrEqual(tolerance);
  });
});

describe("the reported wrap", () => {
  // The headline symptom: one more letter tips the line even though the box visibly still fits.
  it.each(FONT_SIZES)(
    "keeps the reported string plus three characters on one line at fontSize %i",
    async (fontSize) => {
      // A box sized to exactly the run's own painted advance, plus the caret slack the editor adds.
      // Nothing about this box requires a second line — the text is precisely what fits in it.
      const advance = await wholeRunAdvance(ARABIC_PLUS_3, FACE, fontSize);
      const box = new ShapedTextbox(ARABIC_PLUS_3, {
        fontFamily: FACE,
        fontSize,
        width: advance + 2,
        direction: "rtl",
        textAlign: "right",
        splitByGrapheme: true,
      });

      expect(box.textLines).toHaveLength(1);
    },
  );

  it("still wraps when the text genuinely does not fit", async () => {
    // The fix must not become "never wrap". Half the run's own width has to break.
    const advance = await wholeRunAdvance(ARABIC_PLUS_3, FACE, 100);
    const box = new ShapedTextbox(ARABIC_PLUS_3, {
      fontFamily: FACE,
      fontSize: 100,
      width: advance / 2,
      direction: "rtl",
      textAlign: "right",
      splitByGrapheme: true,
    });

    expect(box.textLines.length).toBeGreaterThan(1);
    // And every line it produced fits the box it was wrapped into.
    for (let i = 0; i < box.textLines.length; i++) {
      expect(box.getLineWidth(i)).toBeLessThanOrEqual(box.width + 0.5);
    }
  });

  it("still splits on an explicit newline, which is not soft wrapping", () => {
    const box = new ShapedTextbox(`${ARABIC}\n${ARABIC}`, {
      fontFamily: FACE,
      fontSize: 50,
      width: 4000,
      direction: "rtl",
      splitByGrapheme: true,
    });
    expect(box.textLines).toHaveLength(2);
  });
});

describe("Latin is untouched", () => {
  const LATIN = "Class of 2026 — Graduation";

  // The strongest form of "unchanged": the subclass and stock Fabric must agree exactly, not
  // approximately. Anything the shaped path touched would show up here as a diff.
  const latinOptions = {
    fontFamily: FACE,
    fontSize: 60,
    width: 420,
    textAlign: "left" as const,
    direction: "ltr" as const,
  };

  it("wraps at the same points as stock Fabric", () => {
    const stock = new fabric.Textbox(LATIN, latinOptions);
    const fixed = new ShapedTextbox(LATIN, latinOptions);
    expect(fixed.textLines).toEqual(stock.textLines);
  });

  it("reports the same line widths", () => {
    const stock = new fabric.Textbox(LATIN, latinOptions);
    const fixed = new ShapedTextbox(LATIN, latinOptions);
    for (let i = 0; i < stock.textLines.length; i++) {
      expect(fixed.getLineWidth(i)).toBe(stock.getLineWidth(i));
    }
  });

  it("produces the same caret geometry", () => {
    // `__charBounds` is what positions the cursor, the selection rectangles and pointer hit-testing.
    const stock = new fabric.Textbox(LATIN, latinOptions);
    const fixed = new ShapedTextbox(LATIN, latinOptions);
    stock.initDimensions();
    fixed.initDimensions();
    expect(fixed.__charBounds).toEqual(stock.__charBounds);
  });

  it("keeps the same box height and dynamicMinWidth", () => {
    const stock = new fabric.Textbox(LATIN, { ...latinOptions, splitByGrapheme: false });
    const fixed = new ShapedTextbox(LATIN, { ...latinOptions, splitByGrapheme: false });
    expect(fixed.height).toBe(stock.height);
    expect(fixed.dynamicMinWidth).toBe(stock.dynamicMinWidth);
  });
});

describe("caret and selection offsets", () => {
  // `__charBounds` is populated lazily, and `getLineWidth` is the only thing that populates it —
  // it is the sole caller of `measureLine`. That is exactly why `ShapedTextbox` does *not* override
  // `getLineWidth` with a one-measurement fast path: it would answer correctly and leave the caret
  // with no geometry. Fabric itself always reaches it first in the cursor path
  // (`__getCursorBoundariesOffsets` calls `_getLineLeftOffset` before reading the bounds), so this
  // mirrors production rather than working around it.
  const box = () => {
    const object = new ShapedTextbox(ARABIC, {
      fontFamily: FACE,
      fontSize: 100,
      width: 3000,
      direction: "rtl",
      textAlign: "right",
      splitByGrapheme: true,
    });
    object.getLineWidth(0);
    return object;
  };

  it("advances monotonically, so no character has a negative width", () => {
    // Prefix measurement can regress slightly where a letter's final form is wider than its medial
    // one; the clamp in `_measureLine` is what stops that reaching the caret as a backwards step.
    const bounds = box().__charBounds[0];
    for (let i = 1; i < bounds.length; i++) {
      expect(bounds[i].left).toBeGreaterThanOrEqual(bounds[i - 1].left);
      expect(bounds[i].width).toBeGreaterThanOrEqual(0);
    }
  });

  it("ends exactly at the line width", () => {
    // The trailing bound is where the caret sits at end-of-line. If it disagreed with
    // `getLineWidth`, the cursor would float away from the last glyph — the divergence step 3 of
    // the report was worried about.
    const object = box();
    const bounds = object.__charBounds[0];
    expect(bounds[bounds.length - 1].left).toBeCloseTo(object.getLineWidth(0), 6);
  });

  it("covers the whole line with no gaps", () => {
    const bounds = box().__charBounds[0];
    for (let i = 1; i < bounds.length; i++) {
      expect(bounds[i].left).toBeCloseTo(bounds[i - 1].left + bounds[i - 1].width, 6);
    }
  });
});

describe("mixed Arabic, Latin and digits", () => {
  const MIXED = "دفعة 2026 IT";

  it("measures the run as a whole, not per script", async () => {
    const box = new ShapedTextbox(MIXED, {
      fontFamily: FACE,
      fontSize: 100,
      width: 3000,
      direction: "rtl",
      textAlign: "right",
      splitByGrapheme: true,
    });
    const ctx = await referenceContext();
    ctx.direction = "rtl";
    ctx.font = `normal normal 400px "${FACE}"`;
    // Measured at the cache size and scaled, exactly as the subclass does.
    const expected = (ctx.measureText(MIXED).width * 100) / 400;
    expect(box.getLineWidth(0)).toBeCloseTo(expected, 6);
  });

  it("fits on one line in a box sized to its own advance", async () => {
    const advance = await wholeRunAdvance(MIXED, FACE, 100);
    const box = new ShapedTextbox(MIXED, {
      fontFamily: FACE,
      fontSize: 100,
      width: advance + 2,
      direction: "rtl",
      textAlign: "right",
      splitByGrapheme: true,
    });
    expect(box.textLines).toHaveLength(1);
  });

  it("matches its painted ink", async () => {
    const box = new ShapedTextbox(MIXED, {
      fontFamily: FACE,
      fontSize: 100,
      width: 3000,
      direction: "ltr",
      textAlign: "left",
    });
    // Advance and ink differ by the outer side bearings, which are read off the face here rather
    // than allowed for as a percentage: this run ends in Latin, whose bearings are not the Arabic's.
    // (node-canvas reports `actualBoundingBoxLeft` with the opposite sign to the DOM, hence `-`.)
    const ctx = await referenceContext();
    ctx.font = `normal normal 100px "${FACE}"`;
    const run = ctx.measureText(MIXED);
    const bearings = run.width - (run.actualBoundingBoxRight - run.actualBoundingBoxLeft);
    expect(Math.abs(box.getLineWidth(0) - bearings - renderedInkWidth(box))).toBeLessThanOrEqual(2);
  });
});

describe("the §5.8 constraints are a precondition, and are enforced", () => {
  // charSpacing, per-character styles and text-on-path each break shaping: they push Fabric out of
  // its one-`fillText` shortCut, so it paints glyph by glyph and per-glyph measurement becomes the
  // *correct* measure. The subclass must notice and stand down rather than measure a run the
  // renderer will not draw as one.
  it("falls back to per-character measurement when charSpacing is set", () => {
    const spaced = new ShapedTextbox(ARABIC, {
      fontFamily: FACE,
      fontSize: 400,
      width: 9000,
      charSpacing: 200,
    });
    const stock = new fabric.Textbox(ARABIC, {
      fontFamily: FACE,
      fontSize: 400,
      width: 9000,
      charSpacing: 200,
    });
    expect(spaced.getLineWidth(0)).toBe(stock.getLineWidth(0));
  });

  it("falls back when per-character styles are present", () => {
    const styled = new ShapedTextbox(ARABIC, {
      fontFamily: FACE,
      fontSize: 400,
      width: 9000,
      styles: { 0: { 0: { fill: "#ff0000" } } },
    });
    const stock = new fabric.Textbox(ARABIC, {
      fontFamily: FACE,
      fontSize: 400,
      width: 9000,
      styles: { 0: { 0: { fill: "#ff0000" } } },
    });
    expect(styled.getLineWidth(0)).toBe(stock.getLineWidth(0));
  });
});

describe("the run memo", () => {
  it("does not leak a measurement across a font change", () => {
    // The cache key carries the whole font shorthand, so two sizes of the same string cannot
    // collide — the failure that would make a resized box keep its old width.
    const small = new ShapedTextbox(ARABIC, { fontFamily: FACE, fontSize: 50, width: 9000 });
    const large = new ShapedTextbox(ARABIC, { fontFamily: FACE, fontSize: 200, width: 9000 });
    expect(large.getLineWidth(0)).toBeCloseTo(small.getLineWidth(0) * 4, 6);
  });

  it("re-measures a box whose content switches script", () => {
    // Step 7 of the report: a field going Arabic -> Latin must not lay out on the cached Arabic
    // width. `initDimensions` clears `__lineWidths`, which is what makes the switch re-measure.
    const box = new ShapedTextbox(ARABIC, {
      fontFamily: FACE,
      fontSize: 100,
      width: 3000,
      direction: "rtl",
    });
    const arabicWidth = box.getLineWidth(0);

    box.set({ text: "Class of 2026", direction: "ltr" });
    box.initDimensions();

    expect(box.getLineWidth(0)).not.toBeCloseTo(arabicWidth, 3);
    // And it now agrees with stock Fabric, since the content is no longer Arabic.
    const stock = new fabric.Textbox("Class of 2026", {
      fontFamily: FACE,
      fontSize: 100,
      width: 3000,
      direction: "ltr",
    });
    expect(box.getLineWidth(0)).toBe(stock.getLineWidth(0));
  });
});

describe("the fit, composed as StoleCanvas composes it", () => {
  // `autoFitWidth` in `StoleCanvas` is these three steps: ask the platen how much run it offers at
  // this angle, open the box that wide to find the logical line width, then hug it. The component
  // itself needs a DOM and is not testable here (CONVENTIONS §Frontend tests), but the arithmetic
  // it performs is, and this is the case the report was actually about.
  const PLATEN_W = 250;
  const PLATEN_H = 1600;

  function fittedBox(text: string, fontSize: number, angleDeg: number) {
    const box = new ShapedTextbox(text, {
      fontFamily: FACE,
      fontSize,
      width: 20,
      angle: angleDeg,
      direction: "rtl",
      textAlign: "right",
      splitByGrapheme: true,
    });
    const runLength = platenRunLength(PLATEN_W, PLATEN_H, angleDeg, box.getScaledHeight());
    box.set("width", runLength);
    box.initDimensions();
    const lineWidth = Math.max(...box.textLines.map((_, i) => box.getLineWidth(i)));
    box.set("width", fitBoxWidth({ lineWidth, maxWidth: runLength, minWidth: 20, slack: 2 }));
    box.initDimensions();
    return box;
  }

  it("gives a side print the stole's length, so it stays on one line", () => {
    // The bug: capped at the platen's 250 mm *width*, this string wraps at fontSize 50 even though
    // a side print has 1600 mm of stole to run along.
    const turned = fittedBox(ARABIC_PLUS_3, 50, 90);
    expect(turned.textLines).toHaveLength(1);
    expect(turned.width).toBeGreaterThan(PLATEN_W);
  });

  it.each(FONT_SIZES)(
    "keeps a side print on one line wherever it fits, at fontSize %i",
    async (fontSize) => {
      // The report's criterion is "on one line **in a box where it visually fits**", and that
      // qualifier is doing real work at the top of the range: 400 mm type is a quarter of the
      // stole's length per line, so 16 characters of it cannot fit however it is measured, and
      // wrapping is the correct answer. So the assertion is conditional on the run actually
      // fitting — and where it does not, every line it produced must still fit the box.
      const box = fittedBox(ARABIC_PLUS_3, fontSize, 90);
      const advance = await wholeRunAdvance(ARABIC_PLUS_3, FACE, fontSize);

      if (advance + 2 <= PLATEN_H) {
        expect(box.textLines).toHaveLength(1);
      } else {
        expect(box.textLines.length).toBeGreaterThan(1);
        for (let i = 0; i < box.textLines.length; i++) {
          expect(box.getLineWidth(i)).toBeLessThanOrEqual(box.width + 0.5);
        }
      }
    },
  );

  it("still wraps horizontal text that genuinely exceeds the platen width", () => {
    // The fix must not hand out length the platen does not have. Across the stole, 250 mm is the
    // real ceiling and this string at fontSize 50 is wider than that, so it must break.
    const flat = fittedBox(ARABIC_PLUS_3, 50, 0);
    expect(flat.textLines.length).toBeGreaterThan(1);
    expect(flat.width).toBeLessThanOrEqual(PLATEN_W);
  });

  it("hugs the text rather than reserving the whole run", () => {
    // The other half of the original report: a short string sitting in a box the width of the
    // platen, with a selection rectangle far wider than its own ink.
    const short = fittedBox("علم", 50, 90);
    expect(short.width).toBeLessThan(PLATEN_W);
    expect(short.width).toBeCloseTo(short.getLineWidth(0) + 2, 6);
  });
});

describe("the registry swap that carries resumed designs", () => {
  // `StoleCanvas` registers the subclass so `loadFromJSON` enlivens a saved design as a
  // `ShapedTextbox` rather than a stock `Textbox` — without it a resumed design would silently
  // revert to the inflated per-character measure the moment it was reloaded.
  it("keeps the serialized type, and revives as the subclass", async () => {
    const box = new ShapedTextbox("Class of 2026", { width: 200 });
    // The subclass inherits Fabric's static `type`, so nothing about the payload changes and the
    // T5 server validator keeps seeing exactly the `"Textbox"` it already accepts (Rule 3).
    expect((ShapedTextbox as unknown as { type: string }).type).toBe("Textbox");
    expect((box.toObject() as { type?: string }).type).toBe("Textbox");

    const previous = fabric.classRegistry.getClass("Textbox");
    try {
      fabric.classRegistry.setClass(ShapedTextbox);
      const [revived] = await fabric.util.enlivenObjects([box.toObject()]);
      expect(revived).toBeInstanceOf(ShapedTextbox);
    } finally {
      fabric.classRegistry.setClass(previous as typeof fabric.Textbox);
    }
  });
});
