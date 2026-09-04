import { describe, expect, it } from "vitest";

import {
  FABRIC_DEFAULT_LINE_HEIGHT,
  FABRIC_FONT_SIZE_MULT,
  crossAxisBand,
  fitBoxWidth,
  platenRunLength,
  type FitInputs,
} from "./text-fit";

// The auto-fit decision (SPEC §5.4, §5.7, §5.8-5). The box being wider than its text was reported
// twice, and then a rotated box wrapping six times too early was reported a third time, so the
// cases below are the ones that were actually got wrong rather than invented ones.
//
// The old two-width arbitration (shaped vs Fabric's per-character sum, plus a `softWrap` flag and
// an `rtl` + left/centre carve-out) is gone: `ShapedTextbox` makes Fabric measure Arabic as a whole
// run, so there is only one width now and Fabric wraps on the same number this fits to.

const base: FitInputs = {
  lineWidth: 100,
  maxWidth: 250,
  minWidth: 20,
  slack: 2,
};

describe("platenRunLength", () => {
  // The seeded stoles: a tall narrow strip, which is what makes the angle matter at all.
  const W = 250;
  const H = 1600;

  it("gives the platen width for horizontal text", () => {
    expect(platenRunLength(W, H, 0)).toBeCloseTo(W, 6);
    expect(platenRunLength(W, H, 180)).toBeCloseTo(W, 6);
  });

  it("gives the platen LENGTH for a side print, not its width", () => {
    // The bug: a 90-degree box was capped at 250 mm of a 1600 mm run, so a name that fits the
    // stole end to end wrapped after a quarter of it. `Math.cos(Math.PI / 2)` is 6.1e-17 rather
    // than 0, so this also pins the epsilon that keeps the horizontal limit infinite here.
    expect(platenRunLength(W, H, 90)).toBeCloseTo(H, 6);
    expect(platenRunLength(W, H, 270)).toBeCloseTo(H, 6);
  });

  it("is symmetric in the angle's quadrant", () => {
    // Only |sin| and |cos| matter, so turning the text over must not change how much room it has.
    for (const angle of [30, 150, 210, 330]) {
      expect(platenRunLength(W, H, angle)).toBeCloseTo(platenRunLength(W, H, 30), 6);
    }
  });

  it("takes the tighter of the two axes off-axis", () => {
    // At 45 degrees a run of length L spans L/sqrt(2) on both axes, so the narrow axis binds.
    expect(platenRunLength(W, H, 45)).toBeCloseTo(W * Math.SQRT2, 6);
  });

  it("charges the cross-axis height against the run", () => {
    // A 40 mm-tall line of horizontal type still gets the full width...
    expect(platenRunLength(W, H, 0, 40)).toBeCloseTo(W, 6);
    // ...but turned 90 degrees it eats into the platen's width, not its length, so the run keeps
    // the full 1600 and the height is what has to fit across 250.
    expect(platenRunLength(W, H, 90, 40)).toBeCloseTo(H, 6);
    // Off-axis both axes charge for it.
    expect(platenRunLength(W, H, 45, 40)).toBeLessThan(platenRunLength(W, H, 45));
  });

  it("never returns a negative run for type taller than the platen", () => {
    // Off-axis, a cross-axis bigger than the platen makes the horizontal term negative. Clamped at
    // 0 rather than allowed through: a negative cap would invert `fitBoxWidth`'s min/max and hand
    // back a box wider than the platen instead of a narrow one.
    expect(platenRunLength(W, H, 45, 5000)).toBe(0);
    // Axis-aligned it is not the *run* that overflows but the height, which the §5.4 bounds clamp
    // is what catches — so the run is still the full platen width and this stays positive.
    expect(platenRunLength(W, H, 0, 5000)).toBeCloseTo(W, 6);
  });
});

describe("fitBoxWidth", () => {
  it("hugs the line plus caret slack", () => {
    // The original report: the box was sized from a measure the browser did not paint, leaving
    // empty space beside the text.
    expect(fitBoxWidth(base)).toBe(102);
  });

  it("caps at the run length the platen offers, where Fabric's wrapping takes over", () => {
    expect(fitBoxWidth({ ...base, lineWidth: 400 })).toBe(250);
  });

  it("honours the minimum width for an empty box", () => {
    expect(fitBoxWidth({ ...base, lineWidth: 0 })).toBe(20);
  });

  it("keeps a usable box when the run length collapses below the minimum", () => {
    // A text object rotated into a corner can be promised almost no run; the caret still needs
    // somewhere to sit, and the §5.4 clamp — not the box width — is what refuses the design.
    expect(fitBoxWidth({ ...base, maxWidth: 5 })).toBe(20);
  });
});

// The seeded faces' hhea metrics at 50 mm, which are also what the browser reports as
// `fontBoundingBoxAscent`/`Descent` — the pair `StoleCanvas.inkBand` feeds this.
const AMIRI = { ascentMm: 56.2, descentMm: 31.7 };
const CAIRO = { ascentMm: 65.15, descentMm: 28.55 };

describe("crossAxisBand", () => {
  it("starts at the renderer's first baseline, not at the object's pivot", () => {
    // The phase-7 T1 defect in one assertion. The clamp used to reserve `[0, ascent + descent]`
    // measured down from the pivot; the server inks `[1.13*fs - ascent, 1.13*fs + descent]`. Same
    // height, 0.30 mm lower — and on a side print that 0.30 mm is canvas *x*, which was enough to
    // put a graduate's deepest glyph off the platen and leave their stole with no cut file.
    const band = crossAxisBand({ fontSizeMm: 50, ...AMIRI });

    expect(band.top).toBeCloseTo(0.3, 9);
    expect(band.bottom).toBeCloseTo(88.2, 9);
    // Padding could not have fixed this: it is the same height in a different place.
    expect(band.bottom - band.top).toBeCloseTo(AMIRI.ascentMm + AMIRI.descentMm, 9);
  });

  it("puts ink above the pivot for a face whose ascent exceeds the em box", () => {
    // Cairo's offset is negative, so the old model was wrong in the other direction too — it left
    // room below the object that the renderer never used and none above, where it does.
    const band = crossAxisBand({ fontSizeMm: 50, ...CAIRO });

    expect(band.top).toBeCloseTo(-8.65, 9);
    expect(band.bottom).toBeCloseTo(85.05, 9);
  });

  it("scales with the size, so an auto-shrink can only move ink away from an edge", () => {
    const full = crossAxisBand({ fontSizeMm: 50, ...AMIRI });
    const half = crossAxisBand({
      fontSizeMm: 25,
      ascentMm: AMIRI.ascentMm / 2,
      descentMm: AMIRI.descentMm / 2,
    });

    expect(half.top).toBeCloseTo(full.top / 2, 9);
    expect(half.bottom).toBeCloseTo(full.bottom / 2, 9);
  });

  it("stacks extra lines downward and never moves the top", () => {
    // The first line's ascender is the highest ink whatever follows it.
    const one = crossAxisBand({ fontSizeMm: 50, ...AMIRI });
    const three = crossAxisBand({ fontSizeMm: 50, lineCount: 3, ...AMIRI });
    const advance = 50 * FABRIC_FONT_SIZE_MULT * FABRIC_DEFAULT_LINE_HEIGHT;

    expect(three.top).toBeCloseTo(one.top, 9);
    expect(three.bottom).toBeCloseTo(one.bottom + 2 * advance, 9);
  });

  it("reads a nonsensical line count as the one line the object always draws", () => {
    const one = crossAxisBand({ fontSizeMm: 50, ...AMIRI });

    expect(crossAxisBand({ fontSizeMm: 50, lineCount: 0, ...AMIRI })).toEqual(one);
    expect(crossAxisBand({ fontSizeMm: 50, lineCount: -3, ...AMIRI })).toEqual(one);
  });
});
