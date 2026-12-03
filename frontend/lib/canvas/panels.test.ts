import { describe, expect, it } from "vitest";

import {
  ALONG_LENGTH_ANGLE,
  canvasSize,
  defaultTextAngle,
  nearestPanel,
  panelBounds,
  panelByRole,
  panelLayout,
  panelWraps,
  type PanelSpec,
  type StyleLayout,
} from "./panels";
import { platenRunLength } from "./text-fit";

// The frontend twin of `backend/tests/test_panels.py` (SPEC §5.4, §5.8-7's one-definition rule).
// The numbers here are deliberately the same as the backend's: the editor clamps into these rects
// and the server refuses anything outside them, so a disagreement is a design that looks placed and
// is then rejected.

const side = (role: PanelSpec["role"]): PanelSpec => ({
  role,
  widthMm: 250,
  heightMm: 1600,
  orientation: "ALONG_LENGTH",
  linePolicy: "SINGLE_LINE_AUTOFIT",
  defaultAlign: "start",
});

// The yoke: wide, short, horizontal, centred, wrapping on purpose.
const back = (): PanelSpec => ({
  role: "BACK",
  widthMm: 450,
  heightMm: 450,
  orientation: "HORIZONTAL",
  linePolicy: "MULTI_LINE_WRAP",
  defaultAlign: "center",
});

const STANDARD: StyleLayout = {
  panels: [side("LEFT"), side("RIGHT")],
  gapMm: 40,
  crossAlign: "TOP",
};
const THREE_PLACE: StyleLayout = {
  panels: [side("LEFT"), side("RIGHT"), back()],
  gapMm: 40,
  crossAlign: "TOP",
};
const AMERICAN: StyleLayout = { panels: [side("BAND")], gapMm: 40, crossAlign: "TOP" };

const box = (left: number, top: number, width: number, height: number) => ({
  left,
  top,
  width,
  height,
});

describe("panelLayout", () => {
  it("puts a single band at the origin", () => {
    const panels = panelLayout(AMERICAN);

    expect(panels).toHaveLength(1);
    expect(panels[0]).toMatchObject({ left: 0, top: 0, width: 250, height: 1600 });
    expect(canvasSize(panels)).toEqual({ width: 250, height: 1600 });
  });

  it("lays two side panels out with the gap between them", () => {
    const panels = panelLayout(STANDARD);

    expect(panels.map((panel) => panel.left)).toEqual([0, 290]);
    expect(panels.map((panel) => panel.role)).toEqual(["LEFT", "RIGHT"]);
    expect(canvasSize(panels)).toEqual({ width: 540, height: 1600 });
  });

  it("packs a wider panel by its own width, not a uniform stride", () => {
    const panels = panelLayout(THREE_PLACE);

    expect(panels.map((panel) => panel.left)).toEqual([0, 290, 580]);
    expect(panels[2]).toMatchObject({ width: 450, height: 450 });
    // 580 + 450: the back panel's own width decides where the canvas ends.
    expect(canvasSize(panels)).toEqual({ width: 1030, height: 1600 });
  });

  it("top-aligns the back panel by default, and centres it when told to", () => {
    // Step 5: the yoke sits high on the garment, so top alignment shows where the text lands.
    expect(panelLayout(THREE_PLACE).map((panel) => panel.top)).toEqual([0, 0, 0]);

    const centred = panelLayout({ ...THREE_PLACE, crossAlign: "CENTER" });
    expect(centred[2].top).toBe((1600 - 450) / 2);
    expect(centred.slice(0, 2).map((panel) => panel.top)).toEqual([0, 0]);
  });

  it("carries each panel's own text behaviour", () => {
    const [left, , yoke] = panelLayout(THREE_PLACE);

    expect(left.orientation).toBe("ALONG_LENGTH");
    expect(panelWraps(left)).toBe(false);
    expect(yoke.orientation).toBe("HORIZONTAL");
    expect(panelWraps(yoke)).toBe(true);
    expect(yoke.defaultAlign).toBe("center");
  });

  it("exposes a panel as the clamp's bounds rect", () => {
    expect(panelBounds(panelLayout(THREE_PLACE)[2])).toEqual({
      left: 580,
      top: 0,
      right: 1030,
      bottom: 450,
    });
  });
});

describe("nearestPanel", () => {
  const panels = panelLayout(THREE_PLACE);

  it("keeps an object on the panel it already sits inside", () => {
    expect(nearestPanel(box(10, 10, 100, 50), panels).role).toBe("LEFT");
    expect(nearestPanel(box(300, 10, 100, 50), panels).role).toBe("RIGHT");
    expect(nearestPanel(box(600, 10, 100, 50), panels).role).toBe("BACK");
  });

  it("pulls an object in the gap onto the panel it mostly covers", () => {
    expect(nearestPanel(box(200, 10, 100, 50), panels).role).toBe("LEFT");
    expect(nearestPanel(box(260, 10, 100, 50), panels).role).toBe("RIGHT");
  });

  it("resolves an object dragged past the far edge to the nearest panel, not the first", () => {
    expect(nearestPanel(box(1200, 10, 100, 50), panels).role).toBe("BACK");
  });
});

describe("panelByRole", () => {
  it("is how a style change matches panels up", () => {
    // Step 6 carries content across by role, so the lookup is by role, never by position.
    const standard = panelLayout(STANDARD);
    expect(panelByRole(standard, "LEFT")).toBe(standard[0]);
    expect(panelByRole(standard, "BACK")).toBeUndefined();
    expect(panelByRole(panelLayout(THREE_PLACE), "BACK")?.width).toBe(450);
  });
});

describe("editor layout (step 5)", () => {
  // The back yoke sits high on the garment, so top alignment communicates where the customer's
  // text actually lands. `crossAlign` is the single named value that flips it.
  it("renders the three-place cut as two tall sides with the short yoke top-aligned", () => {
    const [left, right, yoke] = panelLayout(THREE_PLACE);

    expect([left.top, right.top, yoke.top]).toEqual([0, 0, 0]);
    // The yoke is beside the sides, not below or between them.
    expect(yoke.left).toBeGreaterThan(right.left + right.width);
    expect(yoke.height).toBeLessThan(left.height);
  });

  it("keeps the whole surface inside the editor's display budget", () => {
    // StoleCanvas fits the *surface* into 360 x 640 screen px; the widest cut must still fit, or
    // the panels would be scaled down until the canvas overflowed its column.
    const { width, height } = canvasSize(panelLayout(THREE_PLACE));
    const scale = Math.min(360 / width, 640 / height);

    expect(width * scale).toBeLessThanOrEqual(360);
    expect(height * scale).toBeLessThanOrEqual(640);
    // Both side panels stay legible rather than collapsing to a sliver.
    expect(250 * scale).toBeGreaterThan(60);
  });
});

// The twin of `TextOrientation` in `backend/app/core/panels.py`, which defines `along_length` as
// "the text is turned 90° and runs down the strip, so the run it has to fit is the panel's height".
// The editor read a toolbar preference here instead, so side-panel text defaulted to horizontal:
// bounded by the 250 mm cross axis rather than the 1600 mm run, then shrunk again by
// SINGLE_LINE_AUTOFIT to dodge a wrap. That is what made the seeded templates look empty.
describe("defaultTextAngle", () => {
  it("turns a side strip a quarter turn so the run is the panel's length", () => {
    for (const role of ["LEFT", "RIGHT", "BAND"] as const) {
      expect(defaultTextAngle(side(role))).toBe(ALONG_LENGTH_ANGLE);
    }
    expect(ALONG_LENGTH_ANGLE).toBe(90);
  });

  it("leaves the back yoke upright", () => {
    expect(defaultTextAngle(back())).toBe(0);
  });

  it("agrees with platenRunLength about which axis bounds the run", () => {
    // The point of the turn: at the side panel's default angle the run is its 1600 mm length, not
    // its 250 mm width. If these two ever disagree, text is fitted against the wrong axis.
    const strip = side("LEFT");
    expect(platenRunLength(strip.widthMm, strip.heightMm, defaultTextAngle(strip))).toBeCloseTo(
      strip.heightMm,
    );
    const yoke = back();
    expect(platenRunLength(yoke.widthMm, yoke.heightMm, defaultTextAngle(yoke))).toBeCloseTo(
      yoke.widthMm,
    );
  });
});
