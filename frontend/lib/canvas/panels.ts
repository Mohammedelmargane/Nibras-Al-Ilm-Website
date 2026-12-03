// Stole panel geometry — the print areas a style offers, and where they sit (SPEC §5.4, §3).
//
// **The frontend twin of `backend/app/core/panels.py`**, held to the same rule as the Arabic block
// list (§5.8 item 7): the editor clamps into these rects and the validator refuses anything outside
// them, so a disagreement is a design that looks placed and is then rejected.
//
// A stole is sold in **styles**, and a style is a named set of panels, each one pressing:
//
//   STANDARD      LEFT + RIGHT, 250 x 1600            the two sides that hang down
//   THREE_PLACE   + BACK, 450 x 450                   the back sits across the yoke
//   AMERICAN      a single BAND, 250 x 1600           one side only
//
// **A panel is not just a rectangle.** A side panel is a tall strip whose text runs along its
// length and must never wrap — a wrapped side print is a failure, so text auto-fits to one line.
// The back panel is wide and short, its text horizontal, centred, and wrapping is *intended*. Those
// travel with the panel so no component re-decides them.
//
// Values come from the server (`stole.style`), never from constants here: how big a panel is, is
// shop data (Rule 4). This module owns the vocabulary and the placement maths only.
//
// Pure and Fabric-free so it is unit-checkable off-DOM (CONVENTIONS §Frontend tests).

import { clampDelta, type Bounds, type Box } from "./bounds";

export type PanelRole = "LEFT" | "RIGHT" | "BACK" | "BAND";
export type TextOrientation = "ALONG_LENGTH" | "HORIZONTAL";
export type LinePolicy = "SINGLE_LINE_AUTOFIT" | "MULTI_LINE_WRAP";
// Logical, so RTL is built in rather than retrofitted (Rule 5) — never "left"/"right".
export type TextAlign = "start" | "center" | "end";
export type CrossAlign = "TOP" | "CENTER";

// One print area's description, before it is placed — what a `stole_panel` row carries.
export interface PanelSpec {
  role: PanelRole;
  widthMm: number;
  heightMm: number;
  orientation: TextOrientation;
  linePolicy: LinePolicy;
  defaultAlign: TextAlign;
}

// A `PanelSpec` placed in canvas space.
export interface Panel extends PanelSpec {
  index: number;
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface StyleLayout {
  panels: PanelSpec[];
  gapMm: number;
  crossAlign: CrossAlign;
}

// Whether text on this panel may break onto another line (§5.4, step 3).
export function panelWraps(panel: PanelSpec): boolean {
  return panel.linePolicy === "MULTI_LINE_WRAP";
}

// A quarter turn: what `ALONG_LENGTH` means as an angle.
//
// The definition is the backend's, and it is not a preference — `app/core/panels.py` states it as
// the meaning of the enum value: *"`along_length` is a side print: the text is turned 90° and runs
// down the strip, so the run it has to fit is the panel's height."* `platenRunLength` in
// `text-fit.ts` is built on the same fact.
export const ALONG_LENGTH_ANGLE = 90;

// The angle text starts at on this panel, before the customer rotates anything.
//
// **Derived from the panel, not remembered from the toolbar.** A side strip is 250 mm across and
// 1600 mm long; horizontal text on one is bounded by the 250 mm cross-axis, so it can only ever be
// caption-sized, and `SINGLE_LINE_AUTOFIT` then shrinks it further to avoid a wrap. Turning it is
// what unlocks the 1600 mm run the panel actually offers — which is why the row says
// `ALONG_LENGTH` in the first place.
export function defaultTextAngle(panel: PanelSpec): number {
  return panel.orientation === "HORIZONTAL" ? 0 : ALONG_LENGTH_ANGLE;
}

// Place the style's panels left to right in canvas millimetres.
//
// Each starts after everything before it plus one gap per boundary, so panels of differing widths
// pack correctly — a 450 mm back panel does not leave the hole a uniform stride would. On the cross
// axis, TOP puts every panel at y=0 and CENTER centres the short ones against the tallest: the one
// value step 5's constant flips, because the back yoke physically sits high on the garment and top
// alignment communicates where the customer's text actually lands.
export function panelLayout({ panels, gapMm, crossAlign }: StyleLayout): Panel[] {
  const gap = Math.max(0, gapMm);
  const tallest = panels.reduce((max, panel) => Math.max(max, panel.heightMm), 0);

  let cursor = 0;
  return panels.map((spec, index) => {
    const top = crossAlign === "TOP" ? 0 : (tallest - spec.heightMm) / 2;
    const placed: Panel = {
      ...spec,
      index,
      left: cursor,
      top,
      width: spec.widthMm,
      height: spec.heightMm,
    };
    cursor += spec.widthMm + gap;
    return placed;
  });
}

// The full drawing surface the panels span — what the canvas element is sized and scaled to.
export function canvasSize(panels: readonly Panel[]): { width: number; height: number } {
  if (panels.length === 0) return { width: 0, height: 0 };
  return {
    width: Math.max(...panels.map((panel) => panel.left + panel.width)),
    height: Math.max(...panels.map((panel) => panel.top + panel.height)),
  };
}

// One panel as the `Bounds` rect the clamp works in.
export function panelBounds(panel: Panel): Bounds {
  return {
    left: panel.left,
    top: panel.top,
    right: panel.left + panel.width,
    bottom: panel.top + panel.height,
  };
}

// The panel an object belongs to: the one it is already inside, else the one it is **cheapest to
// move into**.
//
// Cost is the clamp itself — the distance `constrain` would have to shift the object to fit it —
// so a box already inside a panel costs nothing and wins outright, and one straddling the gap goes
// to the panel it mostly covers. The server refuses anything not wholly inside a single panel, so
// this decides *which* panel the clamp then snaps it into; the editor's job is to make that
// refusal unreachable (§5.4, "impossible to submit an out-of-bounds design").
//
// **Not centre-to-centre distance** (2026-08-28). That worked only while every panel was the same
// size: a side panel's centre sits at y=800 and the back panel's at y=225, so any object near the
// top of a tall side panel was closer to the *back* panel's centre and got captured by it — a run
// typed at the top of the left side would jump to the yoke. Measuring the move instead makes the
// answer independent of how tall a panel happens to be.
export function nearestPanel(box: Box, panels: readonly Panel[]): Panel {
  let best = panels[0];
  let bestCost = Infinity;
  for (const panel of panels) {
    const { dx, dy } = clampDelta(box, panelBounds(panel));
    const cost = dx * dx + dy * dy;
    if (cost < bestCost) {
      bestCost = cost;
      best = panel;
    }
  }
  return best;
}

// The placed panel filling `role` — how a style change matches panels up (step 6).
export function panelByRole(panels: readonly Panel[], role: PanelRole): Panel | undefined {
  return panels.find((panel) => panel.role === role);
}

// Whether two layouts describe the same drawing surface — the check a remount makes before
// deciding whether a staged design needs carrying across (step 6).
export function sameLayout(a: readonly Panel[], b: readonly Panel[]): boolean {
  return (
    a.length === b.length &&
    a.every((panel, index) => {
      const other = b[index];
      return (
        panel.role === other.role &&
        panel.left === other.left &&
        panel.top === other.top &&
        panel.width === other.width &&
        panel.height === other.height
      );
    })
  );
}
