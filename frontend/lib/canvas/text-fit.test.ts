import { describe, expect, it } from "vitest";

import { canHugShapedInk, fitBoxWidth, type FitInputs } from "./text-fit";

// The auto-fit decision (SPEC §5.7, §5.8-5). The box being wider than its text was reported twice
// before this logic was pulled out of the Fabric component and given tests, so the cases below are
// the ones that were actually got wrong, not invented ones.

const base: FitInputs = {
  shapedWidth: 100,
  fabricWidth: 110,
  maxWidth: 250,
  minWidth: 20,
  slack: 2,
  hugSafe: true,
};

describe("canHugShapedInk", () => {
  it("allows any alignment for ltr, where the two measures agree", () => {
    // Latin does not ligate, so the per-character sum matches the whole-string measure and the
    // alignment offset is right whichever width is used.
    for (const align of ["left", "center", "right", "justify"]) {
      expect(canHugShapedInk("ltr", align)).toBe(true);
    }
    expect(canHugShapedInk(undefined, "center")).toBe(true);
  });

  it("allows rtl only when the text is right-aligned", () => {
    // Fabric's rtl branch sets leftOffset = 0 for right alignment, so a narrower box cannot
    // misplace the line. Left/centre position by `width - fabricWidth` and would shift the text
    // out of its own box.
    expect(canHugShapedInk("rtl", "right")).toBe(true);
    expect(canHugShapedInk("rtl", "left")).toBe(false);
    expect(canHugShapedInk("rtl", "center")).toBe(false);
  });
});

describe("fitBoxWidth", () => {
  it("hugs the painted ink, not Fabric's per-character sum", () => {
    // The Arabic bug: the box was sized from `fabricWidth` (110) while the browser painted 100, so
    // 10 units of empty space sat beside the text.
    expect(fitBoxWidth(base)).toEqual({ width: 102, softWrap: false });
  });

  it("reports that the wrap pass must be bypassed when hugging", () => {
    // Not cosmetic: Fabric wraps by `fabricWidth`, so a 102-wide box would wrap a line it measures
    // at 110 — and `_wrapLine` would then set dynamicMinWidth and push the width back to 110.
    expect(fitBoxWidth(base).softWrap).toBe(false);
  });

  it("keeps Fabric's wrapping when the text is too long for the platen", () => {
    const fit = fitBoxWidth({ ...base, shapedWidth: 400, fabricWidth: 420, maxWidth: 250 });
    expect(fit.softWrap).toBe(true);
    expect(fit.width).toBe(250); // capped at the platen, where it genuinely must wrap
  });

  it("keeps Fabric's measure when the alignment would misplace a narrower box", () => {
    // rtl + centre: correctness beats hugging. The box stays slightly wide rather than shifting the
    // customer's text outside it.
    const fit = fitBoxWidth({ ...base, hugSafe: false });
    expect(fit).toEqual({ width: 112, softWrap: true });
  });

  it("honours the minimum width for an empty box", () => {
    const fit = fitBoxWidth({ ...base, shapedWidth: 0, fabricWidth: 0 });
    expect(fit.width).toBe(20);
  });

  it("hugs even when the whole-string measure is the wider of the two", () => {
    // Measured on the real pinned faces: some (Amiri) measure *wider* as a whole string than
    // per-character, the opposite of Cairo. The box then exceeds Fabric's measure, so it would not
    // have wrapped anyway and bypassing the wrap pass changes nothing — but it must still hug the
    // painted width rather than the narrower sum.
    const fit = fitBoxWidth({ ...base, shapedWidth: 120, fabricWidth: 100 });
    expect(fit.width).toBe(122);
    expect(fit.softWrap).toBe(false);
  });

  it("takes the platen edge as the boundary between hugging and wrapping", () => {
    // Exactly fits (248 + 2 = 250): still hugs.
    expect(fitBoxWidth({ ...base, shapedWidth: 248 }).softWrap).toBe(false);
    // One unit over: falls back to wrapping.
    expect(fitBoxWidth({ ...base, shapedWidth: 249 }).softWrap).toBe(true);
  });
});
