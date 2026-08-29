import { describe, expect, it } from "vitest";

import {
  FABRIC_CONTACT_OPACITY,
  FOLD_OVERLAY_OPACITY,
  STOLE_FOLD_OVERLAY_SRC,
  STOLE_SILHOUETTE_SRC,
  fitToPanel,
} from "./stole-preview";
import { panelBounds, panelLayout, type PanelSpec, type StyleLayout } from "./panels";

// The §5.6 preview's placement maths. The panel shapes are the seeded ones — the same numbers
// `panels.test.ts` uses — because the point of the fit is that **one** asset covers both a 6.4:1
// side strip and a 1:1 yoke (§5.6, "one overlay asset serves every stole colour").

const side = (role: PanelSpec["role"]): PanelSpec => ({
  role,
  widthMm: 250,
  heightMm: 1600,
  orientation: "ALONG_LENGTH",
  linePolicy: "SINGLE_LINE_AUTOFIT",
  defaultAlign: "start",
});

const back = (): PanelSpec => ({
  role: "BACK",
  widthMm: 450,
  heightMm: 450,
  orientation: "HORIZONTAL",
  linePolicy: "MULTI_LINE_WRAP",
  defaultAlign: "center",
});

const THREE_PLACE: StyleLayout = {
  panels: [side("LEFT"), back(), side("RIGHT")],
  gapMm: 40,
  crossAlign: "TOP",
};

// A square placeholder asset, the shape `public/stole/silhouette.svg` is authored on.
const SQUARE = { width: 100, height: 100 };

describe("fitToPanel", () => {
  it("covers the panel's print area exactly", () => {
    const panels = panelLayout(THREE_PLACE);
    for (const panel of panels) {
      const placed = fitToPanel(SQUARE, panel);
      const bounds = panelBounds(panel);
      expect(placed.left).toBe(bounds.left);
      expect(placed.top).toBe(bounds.top);
      expect(placed.left + SQUARE.width * placed.scaleX).toBeCloseTo(bounds.right);
      expect(placed.top + SQUARE.height * placed.scaleY).toBeCloseTo(bounds.bottom);
    }
  });

  it("stretches non-uniformly so one asset serves a side strip and the yoke", () => {
    const [left, yoke] = panelLayout(THREE_PLACE);

    // The 6.4:1 strip: the asset is squeezed across and stretched down.
    const strip = fitToPanel(SQUARE, left);
    expect(strip.scaleX).toBeCloseTo(2.5);
    expect(strip.scaleY).toBeCloseTo(16);
    expect(strip.scaleX).not.toBeCloseTo(strip.scaleY);

    // The 1:1 yoke: the same asset, uniform here only because the panel happens to be square.
    const square = fitToPanel(SQUARE, yoke);
    expect(square.scaleX).toBeCloseTo(4.5);
    expect(square.scaleY).toBeCloseTo(4.5);
  });

  it("places each panel's asset at that panel's own origin, gaps included", () => {
    const [, yoke] = panelLayout(THREE_PLACE);
    // LEFT is 250 wide, then one 40 mm gap.
    expect(fitToPanel(SQUARE, yoke).left).toBe(290);
  });

  it("falls back to an unscaled placement when the asset never decoded", () => {
    const [panel] = panelLayout(THREE_PLACE);
    // Infinity/NaN in a Fabric transform renders nothing and reports nothing, so the degenerate
    // case has to be caught here rather than discovered as a blank canvas.
    const placed = fitToPanel({ width: 0, height: 0 }, panel);
    expect(placed.scaleX).toBe(1);
    expect(placed.scaleY).toBe(1);
    expect(placed.left).toBe(panel.left);
    expect(placed.top).toBe(panel.top);
  });
});

describe("preview constants", () => {
  it("keeps the contact pass subtle and the fold pass full strength", () => {
    expect(FOLD_OVERLAY_OPACITY).toBe(1);
    expect(FABRIC_CONTACT_OPACITY).toBeGreaterThan(0);
    expect(FABRIC_CONTACT_OPACITY).toBeLessThan(FOLD_OVERLAY_OPACITY);
  });

  it("points at the two swappable assets and nothing else (Q10)", () => {
    // The Q10 contract is that replacing these two files is the entire change. If a third asset
    // path or an inlined data URI ever appears, that promise has quietly stopped being true.
    expect(STOLE_SILHOUETTE_SRC).toBe("/stole/silhouette.svg");
    expect(STOLE_FOLD_OVERLAY_SRC).toBe("/stole/fold-overlay.png");
  });
});
