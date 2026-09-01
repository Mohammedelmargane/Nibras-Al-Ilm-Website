// The §7 field badge's placement (Phase-6 T10). The badge exists so a customer can tell the box the
// class list overwrites from the box that prints as typed, which it only does if it is actually on
// screen — so what is worth pinning is the two forced placements, not the happy path.

import { describe, expect, it } from "vitest";

import { BADGE_CHIP_HEIGHT, BADGE_CHIP_PAD_X, badgeLayout, toScreen } from "./field-badge";

// The shape `lib/canvas/viewport.ts` guarantees: scale and translate, never rotation or skew.
const vpt = (zoom: number, tx = 0, ty = 0) => [zoom, 0, 0, zoom, tx, ty];
const IDENTITY = vpt(1);
const VIEWPORT = { width: 800, height: 600 };
const LABEL = 30;
const CHIP_WIDTH = LABEL + BADGE_CHIP_PAD_X * 2;

describe("toScreen", () => {
  it("is the box itself at the fit view", () => {
    expect(toScreen({ left: 40, top: 100, width: 200, height: 50 }, IDENTITY)).toEqual({
      x: 40,
      y: 100,
      width: 200,
      height: 50,
    });
  });

  it("applies the zoom and the pan a pinch wrote", () => {
    expect(toScreen({ left: 40, top: 100, width: 200, height: 50 }, vpt(0.5, 12, -30))).toEqual({
      x: 32,
      y: 20,
      width: 100,
      height: 25,
    });
  });
});

describe("badgeLayout", () => {
  it("hangs the chip above the object's canvas-left corner", () => {
    const { outline, chip, label } = badgeLayout(
      { left: 100, top: 200, width: 150, height: 40 },
      IDENTITY,
      VIEWPORT,
      LABEL,
    );

    expect(outline).toEqual({ x: 100, y: 200, width: 150, height: 40 });
    expect(chip.x).toBe(100);
    expect(chip.y).toBeLessThan(outline.y);
    expect(chip.y + chip.height).toBeLessThanOrEqual(outline.y);
    expect(chip.width).toBe(CHIP_WIDTH);
    // Vertically centred in the chip: the canvas draws the key with `textBaseline: "middle"`.
    expect(label).toEqual({ x: chip.x + BADGE_CHIP_PAD_X, y: chip.y + BADGE_CHIP_HEIGHT / 2 });
  });

  // Not a corner case: a new text object is created near the top of its panel, and a side print
  // runs down from there, so most badged objects are at the top of the element.
  it("flips the chip inside the outline when there is no room above it", () => {
    const { outline, chip } = badgeLayout(
      { left: 100, top: 2, width: 150, height: 40 },
      IDENTITY,
      VIEWPORT,
      LABEL,
    );

    expect(chip.y).toBeGreaterThanOrEqual(outline.y);
    expect(chip.y).toBeLessThan(outline.y + outline.height);
  });

  it("never drops the chip below the object it labels", () => {
    // A very short object at the top edge: flipping must not put the chip past its own bottom,
    // where it would sit over whatever is underneath and label the wrong box.
    const box = { left: 100, top: 0, width: 150, height: 60 };
    const { outline, chip } = badgeLayout(box, IDENTITY, VIEWPORT, LABEL);

    expect(chip.y).toBeLessThan(outline.y + outline.height);
  });

  it("keeps the chip inside the element when a pinch pushes the corner off it", () => {
    const wide = badgeLayout(
      { left: 0, top: 300, width: 100, height: 40 },
      vpt(1, -50),
      VIEWPORT,
      LABEL,
    );
    expect(wide.outline.x).toBe(-50); // the object's corner really is off the element
    expect(wide.chip.x).toBe(0); // the chip is not

    const far = badgeLayout(
      { left: 790, top: 300, width: 100, height: 40 },
      IDENTITY,
      VIEWPORT,
      LABEL,
    );
    expect(far.chip.x).toBe(VIEWPORT.width - CHIP_WIDTH);
    expect(far.chip.x + far.chip.width).toBeLessThanOrEqual(VIEWPORT.width);
  });

  it("does not push the chip off the start edge to fit an over-wide key", () => {
    // 32 characters is a legal key (`FIELD_KEY_PATTERN`), and a narrow phone is a legal viewport.
    const { chip } = badgeLayout(
      { left: 10, top: 300, width: 100, height: 40 },
      IDENTITY,
      { width: 60, height: 600 },
      400,
    );

    expect(chip.x).toBe(0);
  });
});
