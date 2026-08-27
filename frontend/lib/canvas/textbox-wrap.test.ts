import { beforeAll, describe, expect, it } from "vitest";

// Drives the **real** pinned `fabric@6.9.1` against a real canvas backend, to check the two
// mechanical claims `text-fit.ts` depends on. Both are pure Fabric behaviour and hold on any text
// engine, which is what makes them testable here:
//
//   1. A box narrower than Fabric's own line width **wraps** — the reason the shaped-width fit
//      needs the wrap pass bypassed at all.
//   2. `_wrapLine` sets `dynamicMinWidth`, which `initDimensions` uses to force the width back up —
//      so merely setting a narrower width is not enough, and the bypass must remove that too.
//
// **What this cannot check:** the browser-vs-node shaping divergence itself. Measured on the pinned
// faces through node-canvas, the per-character sum and the whole-string measure agree to 0.3 % for
// Cairo and differ by −15 % for Amiri — neither matching the ~8.7 % ADR-001 measured in a browser.
// node-canvas shapes through Pango/Cairo, not the browser's engine, so it is not a proxy for it.
// The size of the gap therefore still needs the ADR-001 browser spike; what is covered here is that
// the fit *mechanism* behaves as `text-fit.ts` assumes.

type FabricModule = typeof import("fabric/node");
let fabric: FabricModule;

// The same pinned binaries the editor ships (§5.8-6), converted woff2 → ttf because node-canvas
// registers sfnt only. Absent, the tests fall back to the default face — the wrapping mechanics
// under test do not depend on which face is used.
const FONT_DIR = process.env.NIBRAS_TEST_FONT_DIR;

beforeAll(async () => {
  if (FONT_DIR) {
    const { registerFont } = await import("canvas");
    for (const [file, family] of [
      ["cairo.ttf", "Cairo"],
      ["amiri.ttf", "Amiri"],
      ["roboto.ttf", "Roboto"],
    ] as const) {
      try {
        registerFont(`${FONT_DIR}/${file}`, { family });
      } catch {
        // Missing face: fall through to the default sans.
      }
    }
  }
  fabric = await import("fabric/node");
});

// A single-line box opened wide enough that nothing soft-wraps, so `textLines` is the logical line.
function boxAtNaturalWidth(text: string, fontFamily: string) {
  const box = new fabric.Textbox(text, { fontFamily, fontSize: 50, width: 4000, charSpacing: 0 });
  box.initDimensions();
  return box;
}

// The production override, verbatim in behaviour: an auto-fit box never soft-wraps, so the wrap
// pass is replaced by a plain grapheme split of each logical line.
function bypassSoftWrap(box: InstanceType<FabricModule["Textbox"]>) {
  (box as unknown as { _wrapText: (lines: string[]) => string[][] })._wrapText = (lines) =>
    lines.map((line) => box.graphemeSplit(line));
}

describe("Fabric's wrapping is what forces the bypass", () => {
  it("wraps a line into a box narrower than its per-character width", () => {
    const box = boxAtNaturalWidth("Class of 2026", "Roboto");
    const natural = box.getLineWidth(0);
    expect(box.textLines).toHaveLength(1);

    // Shrink below Fabric's own measure, as hugging the (narrower) shaped width would.
    box.set("width", natural * 0.85);
    box.initDimensions();

    expect(box.textLines.length).toBeGreaterThan(1); // claim 1: it wraps
  });

  it("forces the width back up via dynamicMinWidth, so a narrow set alone does not hold", () => {
    // Word splitting makes the longest word unbreakable, which is what populates dynamicMinWidth —
    // the mechanism that would silently undo a shaped-width fit.
    const box = boxAtNaturalWidth("Graduation", "Roboto");
    box.set("splitByGrapheme", false);
    const natural = box.getLineWidth(0);

    box.set("width", natural * 0.5);
    box.initDimensions();

    expect(box.dynamicMinWidth).toBeGreaterThan(0);
    expect(box.width).toBeGreaterThan(natural * 0.5); // claim 2: pushed back up
  });
});

describe("the bypass makes a shaped-width box hold", () => {
  it("keeps one line and the requested width, well under Fabric's own measure", () => {
    const box = boxAtNaturalWidth("Class of 2026", "Roboto");
    const natural = box.getLineWidth(0);

    bypassSoftWrap(box);
    box.set("width", natural * 0.85);
    box.initDimensions();

    expect(box.textLines).toHaveLength(1); // no wrap
    expect(box.width).toBeCloseTo(natural * 0.85, 5); // and not pushed back up
    expect(box.dynamicMinWidth).toBe(0); // the mechanism that would push it never ran
  });

  it("still splits on an explicit newline, which is not soft wrapping", () => {
    const box = boxAtNaturalWidth("Class of\n2026", "Roboto");
    bypassSoftWrap(box);
    box.set("width", 40);
    box.initDimensions();

    // Two logical lines from the "\n", and only two — no soft wrap despite the very narrow box.
    expect(box.textLines).toHaveLength(2);
  });

  it("applies to Arabic identically — the mechanism is script-independent", () => {
    const box = boxAtNaturalWidth("تهانينا للخريجين", "Cairo");
    const natural = box.getLineWidth(0);

    bypassSoftWrap(box);
    box.set("width", natural * 0.8);
    box.initDimensions();

    expect(box.textLines).toHaveLength(1);
    expect(box.width).toBeCloseTo(natural * 0.8, 5);
  });
});
