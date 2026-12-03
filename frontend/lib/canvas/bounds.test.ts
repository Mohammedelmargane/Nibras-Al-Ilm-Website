import { describe, expect, it } from "vitest";

import {
  clampDelta,
  isWithin,
  rotatedBounds,
  rotatedBoundsAbout,
  type Bounds,
} from "./bounds";

// Print-area geometry (SPEC §5.4). This is the maths that decides whether a design can be
// submitted, and it has to agree with the server's `render/scene._placement`
// (`translate(left, top) · rotate(angle) · scale(...)`) — the editor's box is the *generous*
// measure and must contain the ink the server measures, or the editor accepts designs the server
// then rejects. That divergence shipped once (the clamp ignored rotation entirely), which is why
// these are tests rather than a manual check.

const PLATEN: Bounds = { left: 0, top: 0, right: 250, bottom: 1600 };

describe("clampDelta", () => {
  it("leaves a box that is already inside alone", () => {
    expect(clampDelta({ left: 10, top: 10, width: 50, height: 50 }, PLATEN)).toEqual({
      dx: 0,
      dy: 0,
    });
  });

  it("pushes a box back in from the start edges", () => {
    expect(clampDelta({ left: -8, top: -3, width: 50, height: 50 }, PLATEN)).toEqual({
      dx: 8,
      dy: 3,
    });
  });

  it("pushes a box back in from the end edges", () => {
    // 240 + 50 = 290, which is 40 past the 250 mm platen width.
    expect(clampDelta({ left: 240, top: 10, width: 50, height: 50 }, PLATEN)).toEqual({
      dx: -40,
      dy: 0,
    });
  });

  it("pins an oversized box to the start edge rather than oscillating", () => {
    // Wider than the platen: no position is fully inside, so the start edge is the honest choice.
    const { dx } = clampDelta({ left: 30, top: 10, width: 400, height: 50 }, PLATEN);
    expect(dx).toBe(-30);
  });

  it("agrees with isWithin", () => {
    expect(isWithin({ left: 10, top: 10, width: 50, height: 50 }, PLATEN)).toBe(true);
    expect(isWithin({ left: -1, top: 10, width: 50, height: 50 }, PLATEN)).toBe(false);
  });
});

describe("rotatedBounds", () => {
  const box = { left: 20, top: 100, width: 150, height: 40 };

  it("returns the box untouched at 0°", () => {
    expect(rotatedBounds(box, 0)).toEqual(box);
  });

  it("swaps the extents at 90° and turns about the left/top pivot", () => {
    // Rotating (0,0)-(w,h) by +90° about the pivot sends (w,0) to (0,w) and (0,h) to (-h,0):
    // the box ends up spanning x ∈ [left-h, left] and y ∈ [top, top+w].
    const turned = rotatedBounds(box, 90);
    expect(turned.left).toBeCloseTo(20 - 40, 6);
    expect(turned.top).toBeCloseTo(100, 6);
    expect(turned.width).toBeCloseTo(40, 6);
    expect(turned.height).toBeCloseTo(150, 6);
  });

  it("mirrors the box through the pivot at 180°", () => {
    const turned = rotatedBounds(box, 180);
    expect(turned.left).toBeCloseTo(20 - 150, 6);
    expect(turned.top).toBeCloseTo(100 - 40, 6);
    expect(turned.width).toBeCloseTo(150, 6);
    expect(turned.height).toBeCloseTo(40, 6);
  });

  it("grows the axis-aligned extent at 45°, never shrinking below either side", () => {
    const turned = rotatedBounds(box, 45);
    const diagonal = (150 + 40) / Math.SQRT2;
    expect(turned.width).toBeCloseTo(diagonal, 6);
    expect(turned.height).toBeCloseTo(diagonal, 6);
  });

  it("is 360°-periodic", () => {
    const a = rotatedBounds(box, 30);
    const b = rotatedBounds(box, 390);
    expect(a.left).toBeCloseTo(b.left, 6);
    expect(a.top).toBeCloseTo(b.top, 6);
    expect(a.width).toBeCloseTo(b.width, 6);
    expect(a.height).toBeCloseTo(b.height, 6);
  });

  it("treats a negative angle as the equivalent positive turn", () => {
    const a = rotatedBounds(box, -90);
    const b = rotatedBounds(box, 270);
    expect(a.left).toBeCloseTo(b.left, 6);
    expect(a.top).toBeCloseTo(b.top, 6);
  });

  it("keeps the area of the rotated rectangle (a rotation cannot shrink the object)", () => {
    for (const angle of [0, 15, 30, 45, 90, 135, 180, 270, 315]) {
      const turned = rotatedBounds(box, angle);
      // The axis-aligned box of a rotated rectangle always contains the rectangle itself.
      expect(turned.width * turned.height).toBeGreaterThanOrEqual(150 * 40 - 1e-9);
    }
  });
});

describe("the rotated clamp, end to end", () => {
  // The regression this pair exists for: before the fix, a rotated object reported the *unrotated*
  // extent, so the clamp thought a 90° object at left=20 was comfortably inside while its real ink
  // sat 20 mm off the platen. Clamping the rotated box must land it exactly on the edge.
  it("snaps a rotated object fully onto the platen", () => {
    const local = { left: 20, top: 100, width: 150, height: 40 };
    const turned = rotatedBounds(local, 90);
    expect(turned.left).toBeLessThan(0); // hangs off the start edge

    const { dx, dy } = clampDelta(turned, PLATEN);
    const snapped = rotatedBounds({ ...local, left: local.left + dx, top: local.top + dy }, 90);

    expect(snapped.left).toBeCloseTo(0, 6);
    expect(isWithin(snapped, PLATEN)).toBe(true);
  });

  it("reports the unrotated box as inside — the exact case the old code got wrong", () => {
    // Same object, measured without the rotation: it looks fine, which is why the bug was invisible.
    const local = { left: 20, top: 100, width: 150, height: 40 };
    expect(isWithin(local, PLATEN)).toBe(true);
    expect(isWithin(rotatedBounds(local, 90), PLATEN)).toBe(false);
  });
});

describe("rotatedBoundsAbout", () => {
  // The general form the §5.7 curve needed: a curved object's ink is a box **offset from** its
  // left/top pivot (Fabric places the letters around the object's centre), and turning it about its
  // own corner instead of the pivot would put a rotated curved side print somewhere else entirely.
  it("is `rotatedBounds` when the local box starts at the pivot", () => {
    const box = { left: 20, top: 100, width: 150, height: 40 };
    for (const angle of [0, 30, 90, 200, -45]) {
      expect(rotatedBoundsAbout({ x: box.left, y: box.top }, { ...box, left: 0, top: 0 }, angle))
        .toEqual(rotatedBounds(box, angle));
    }
  });

  it("carries the offset through the rotation", () => {
    // A 10 x 10 box sitting 100 mm to the right of the pivot swings to 100 mm *below* it at 90°.
    const turned = rotatedBoundsAbout(
      { x: 50, y: 50 },
      { left: 100, top: 0, width: 10, height: 10 },
      90,
    );
    expect(turned.left).toBeCloseTo(50 - 10, 9);
    expect(turned.top).toBeCloseTo(50 + 100, 9);
    expect(turned.width).toBeCloseTo(10, 9);
    expect(turned.height).toBeCloseTo(10, 9);
  });

  it("leaves an offset box where it is at zero degrees", () => {
    expect(
      rotatedBoundsAbout({ x: 50, y: 50 }, { left: -20, top: -30, width: 10, height: 12 }, 0),
    ).toEqual({ left: 30, top: 20, width: 10, height: 12 });
  });
});
