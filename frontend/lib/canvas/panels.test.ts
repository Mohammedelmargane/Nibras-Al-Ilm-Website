import { describe, expect, it } from "vitest";

import { canvasSize, nearestPanel, panelBounds, panelLayout } from "./panels";

// The frontend twin of `backend/tests/test_panels.py` (SPEC §5.4, §5.8-7's one-definition rule).
// The numbers here are deliberately the same as the backend's: the editor clamps into these rects
// and the server refuses anything outside them, so a disagreement is a design that looks placed and
// is then rejected.

const PLATEN = { panelWidthMm: 250, panelHeightMm: 1600 };

const box = (left: number, top: number, width: number, height: number) => ({
  left,
  top,
  width,
  height,
});

describe("panelLayout", () => {
  it("defaults to the pre-panel geometry: one panel at the origin", () => {
    const panels = panelLayout(PLATEN);

    expect(panels).toHaveLength(1);
    expect(panels[0]).toMatchObject({ left: 0, top: 0, width: 250, height: 1600 });
    expect(canvasSize(panels)).toEqual({ width: 250, height: 1600 });
  });

  it("lays two panels side by side with the gap between them", () => {
    const panels = panelLayout({ ...PLATEN, panelCount: 2, panelGapMm: 40 });

    expect(panels.map((panel) => panel.left)).toEqual([0, 290]);
    // Every panel is the same platen; only its offset differs.
    expect(new Set(panels.map((panel) => panel.width))).toEqual(new Set([250]));
    // The canvas spans both panels and the gap, and gains no height.
    expect(canvasSize(panels)).toEqual({ width: 540, height: 1600 });
  });

  it("floors the panel count at one", () => {
    expect(panelLayout({ ...PLATEN, panelCount: 0 })).toHaveLength(1);
  });

  it("exposes a panel as the clamp's bounds rect", () => {
    const panels = panelLayout({ ...PLATEN, panelCount: 2, panelGapMm: 40 });

    expect(panelBounds(panels[1])).toEqual({ left: 290, top: 0, right: 540, bottom: 1600 });
  });
});

describe("nearestPanel", () => {
  const panels = panelLayout({ ...PLATEN, panelCount: 2, panelGapMm: 40 });

  it("keeps an object on the panel it already sits inside", () => {
    expect(nearestPanel(box(10, 10, 100, 50), panels).index).toBe(0);
    expect(nearestPanel(box(300, 10, 100, 50), panels).index).toBe(1);
  });

  it("pulls an object in the gap onto the panel it mostly covers", () => {
    // Mostly over the left panel, overlapping the right panel's edge by a sliver.
    expect(nearestPanel(box(200, 10, 100, 50), panels).index).toBe(0);
    // Mostly over the right panel.
    expect(nearestPanel(box(260, 10, 100, 50), panels).index).toBe(1);
  });

  it("resolves an object dragged past the far edge to the nearest panel, not the first", () => {
    expect(nearestPanel(box(600, 10, 100, 50), panels).index).toBe(1);
  });
});
