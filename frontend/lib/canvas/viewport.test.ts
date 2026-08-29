// The §14 mobile viewport (Phase-5 T14).
//
// The claim that matters most is structural: every transform this module produces is a uniform
// scale plus a translation, so there is no arrangement of pinches and pans that can reach an object
// coordinate (Hard Rule 6). The walkthrough asserts the same thing empirically — `canvas.toJSON()`
// unchanged across a zoom — but a shape assertion holds for gestures nobody thought to try.
//
// The rest pins the two behaviours a customer notices: the canvas element never outgrows the space
// it was given (the phone-overflow defect this task closes), and the stole cannot be flicked out of
// the frame.

import { describe, expect, it } from "vitest";

import {
  MAX_ZOOM_FACTOR,
  type ViewportTransform,
  clampPan,
  fitCanvas,
  fitScale,
  fitTransform,
  gestureTransform,
  isFitted,
  touchSpan,
} from "./viewport";

// A two-panel stole surface, roughly what the seeded standard cut measures.
const SURFACE = { width: 250, height: 900 };
const PAD = 12;
// A phone content box: 360 px viewport less the page's own padding.
const PHONE = { width: 328, height: 520 };

function expectViewportShape(vt: ViewportTransform) {
  expect(vt[1]).toBe(0);
  expect(vt[2]).toBe(0);
  expect(vt[0]).toBe(vt[3]);
  expect(vt.every((value) => Number.isFinite(value))).toBe(true);
}

describe("fitCanvas", () => {
  it("keeps the element inside the space it was given", () => {
    const fit = fitCanvas(SURFACE, PHONE, PAD);
    expect(fit.width).toBeLessThanOrEqual(PHONE.width);
    expect(fit.height).toBeLessThanOrEqual(PHONE.height);
  });

  it("sizes from the limiting axis — a tall stole in a short frame is height-bound", () => {
    const fit = fitCanvas(SURFACE, PHONE, PAD);
    // 900 mm into 520 − 24 px is far tighter than 250 mm into 328 − 24 px.
    expect(fit.scale).toBeCloseTo((PHONE.height - PAD * 2) / SURFACE.height, 10);
    expect(fit.height).toBeCloseTo(PHONE.height, 10);
  });

  it("reserves the pad on both sides rather than adding it on top", () => {
    const fit = fitCanvas(SURFACE, PHONE, PAD);
    expect(fit.width).toBeCloseTo(SURFACE.width * fit.scale + PAD * 2, 10);
  });

  it("survives a container that has not been laid out yet", () => {
    const fit = fitCanvas(SURFACE, { width: 0, height: 0 }, PAD);
    expect(Number.isFinite(fit.scale)).toBe(true);
    expect(fit.scale).toBeGreaterThan(0);
  });
});

describe("fitTransform", () => {
  it("centres the surface and is reported as fitted", () => {
    const { width, height, scale } = fitCanvas(SURFACE, PHONE, PAD);
    const vt = fitTransform(scale, SURFACE, { width, height }, PAD);
    expectViewportShape(vt);
    expect(vt[0]).toBe(scale);
    expect(isFitted(vt, scale)).toBe(true);
    // The element was sized to the content, so both axes sit exactly on the pad.
    expect(vt[4]).toBeCloseTo(PAD, 6);
    expect(vt[5]).toBeCloseTo(PAD, 6);
  });
});

describe("gestureTransform", () => {
  const { width, height, scale } = fitCanvas(SURFACE, PHONE, PAD);
  const canvasPx = { width, height };
  const limits = { fitScale: scale, surfaceMm: SURFACE, canvasPx, padPx: PAD };
  const start = fitTransform(scale, SURFACE, canvasPx, PAD);
  const centre = { x: width / 2, y: height / 2 };

  it("scales by the pinch ratio about the midpoint", () => {
    const vt = gestureTransform(
      { start, startDistance: 100, distance: 200, startCentre: centre, centre },
      limits,
    );
    expectViewportShape(vt);
    expect(vt[0]).toBeCloseTo(scale * 2, 6);
    // The scene point under a stationary midpoint stays under it.
    const before = (centre.x - start[4]) / start[0];
    const after = (centre.x - vt[4]) / vt[0];
    expect(after).toBeCloseTo(before, 6);
  });

  it("stops at MAX_ZOOM_FACTOR", () => {
    const vt = gestureTransform(
      { start, startDistance: 10, distance: 1000, startCentre: centre, centre },
      limits,
    );
    expect(vt[0]).toBeCloseTo(scale * MAX_ZOOM_FACTOR, 6);
  });

  it("never zooms out below the fit scale, and re-centres when it clamps", () => {
    const vt = gestureTransform(
      { start, startDistance: 500, distance: 5, startCentre: centre, centre },
      limits,
    );
    expect(vt[0]).toBeCloseTo(scale, 6);
    expect(isFitted(vt, scale)).toBe(true);
    expect(vt[4]).toBeCloseTo(PAD, 6);
    expect(vt[5]).toBeCloseTo(PAD, 6);
  });

  it("treats a moved midpoint at an unchanged separation as a pure pan", () => {
    // Zoom in first so there is somewhere to pan to.
    const zoomed = gestureTransform(
      { start, startDistance: 100, distance: 300, startCentre: centre, centre },
      limits,
    );
    const panned = gestureTransform(
      {
        start: zoomed,
        startDistance: 120,
        distance: 120,
        startCentre: centre,
        centre: { x: centre.x, y: centre.y + 40 },
      },
      limits,
    );
    expect(panned[0]).toBeCloseTo(zoomed[0], 10);
    expect(panned[4]).toBeCloseTo(zoomed[4], 10);
    expect(panned[5]).toBeCloseTo(zoomed[5] + 40, 10);
  });

  it("holds the surface inside the frame however hard it is flicked", () => {
    const zoomed = gestureTransform(
      { start, startDistance: 100, distance: 400, startCentre: centre, centre },
      limits,
    );
    for (const target of [
      { x: -5000, y: -5000 },
      { x: 5000, y: 5000 },
      { x: -5000, y: 5000 },
    ]) {
      const vt = gestureTransform(
        { start: zoomed, startDistance: 100, distance: 100, startCentre: centre, centre: target },
        limits,
      );
      expectViewportShape(vt);
      const contentWidth = SURFACE.width * vt[0];
      const contentHeight = SURFACE.height * vt[0];
      // The content still covers the padded frame on every side.
      expect(vt[4]).toBeLessThanOrEqual(PAD + 1e-6);
      expect(vt[4] + contentWidth).toBeGreaterThanOrEqual(width - PAD - 1e-6);
      expect(vt[5]).toBeLessThanOrEqual(PAD + 1e-6);
      expect(vt[5] + contentHeight).toBeGreaterThanOrEqual(height - PAD - 1e-6);
    }
  });

  it("is a no-op for a degenerate touch pair rather than producing NaN", () => {
    const vt = gestureTransform(
      { start, startDistance: 0, distance: 0, startCentre: centre, centre },
      limits,
    );
    expectViewportShape(vt);
    expect(vt[0]).toBeCloseTo(scale, 10);
  });

  it("only ever returns a uniform scale + translation, whatever the gesture", () => {
    let vt = start;
    for (const [ratio, dx, dy] of [
      [1.7, 30, -80],
      [0.4, -200, 500],
      [3.1, 12, 9],
      [0.9, -40, -40],
    ] as const) {
      vt = gestureTransform(
        {
          start: vt,
          startDistance: 100,
          distance: 100 * ratio,
          startCentre: centre,
          centre: { x: centre.x + dx, y: centre.y + dy },
        },
        limits,
      );
      expectViewportShape(vt);
      expect(vt[0]).toBeGreaterThanOrEqual(scale - 1e-9);
      expect(vt[0]).toBeLessThanOrEqual(scale * MAX_ZOOM_FACTOR + 1e-9);
    }
  });
});

describe("clampPan", () => {
  it("centres content smaller than its frame", () => {
    const vt = clampPan(
      [1, 0, 0, 1, 999, -999],
      { width: 100, height: 100 },
      { width: 200, height: 200 },
      10,
    );
    expect(vt[4]).toBeCloseTo(10 + (180 - 100) / 2, 10);
    expect(vt[5]).toBeCloseTo(10 + (180 - 100) / 2, 10);
  });
});

describe("touchSpan", () => {
  it("reports the midpoint and separation of two touches", () => {
    const span = touchSpan({ x: 0, y: 0 }, { x: 30, y: 40 });
    expect(span.centre).toEqual({ x: 15, y: 20 });
    expect(span.distance).toBe(50);
  });
});

describe("fitScale", () => {
  it("falls back rather than dividing by a zero-sized surface", () => {
    expect(fitScale({ width: 0, height: 0 }, PHONE, PAD)).toBe(1);
  });
});
