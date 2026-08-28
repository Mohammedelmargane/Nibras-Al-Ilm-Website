// Stole panel geometry — where the print areas sit in canvas space (SPEC §5.4, §3).
//
// **The frontend twin of `backend/app/core/panels.py`**, and held to the same rule as the Arabic
// block list (§5.8 item 7): the editor's clamp and the server's bounds check must agree on exactly
// where each panel starts, or a design that looks placed will be refused — change one, change the
// other.
//
// A graduation stole hangs as two panels, one down each side, and each is pressed as its own job:
// `print_area_width_mm/height_mm` is the platen limit of *one* panel, not of the garment. Panel `i`
// occupies `x ∈ [i * (width + gap), i * (width + gap) + width]`, `y ∈ [0, height]`, in millimetres
// with the origin at the first panel's top-left — the space `canvas.toJSON()` coordinates are
// already in (§5.4's 1-unit-per-mm rule).
//
// A one-panel stole is exactly what it was before this existed: a single rect at the origin, no
// offset, no gap. That is why the defaults are 1 and 0.
//
// Pure and Fabric-free so it is unit-checkable off-DOM (CONVENTIONS §Frontend tests).

import type { Box, Bounds } from "./bounds";

export const DEFAULT_PANEL_COUNT = 1;
export const DEFAULT_PANEL_GAP_MM = 0;

export interface Panel {
  index: number;
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface PanelLayoutInputs {
  panelWidthMm: number;
  panelHeightMm: number;
  panelCount?: number;
  panelGapMm?: number;
}

// The stole's panels, left to right, in canvas millimetres. `panelCount` is floored at 1: a stole
// with no panels is not a thing a customer can buy, and an empty layout would leave the clamp with
// nowhere to put an object.
export function panelLayout({
  panelWidthMm,
  panelHeightMm,
  panelCount = DEFAULT_PANEL_COUNT,
  panelGapMm = DEFAULT_PANEL_GAP_MM,
}: PanelLayoutInputs): Panel[] {
  const count = Math.max(1, Math.floor(panelCount));
  const gap = Math.max(0, panelGapMm);
  return Array.from({ length: count }, (_, index) => ({
    index,
    left: index * (panelWidthMm + gap),
    top: 0,
    width: panelWidthMm,
    height: panelHeightMm,
  }));
}

// The full drawing surface the panels span — what the canvas element is sized and scaled to.
export function canvasSize(panels: readonly Panel[]): { width: number; height: number } {
  if (panels.length === 0) return { width: 0, height: 0 };
  const last = panels[panels.length - 1];
  return {
    width: last.left + last.width,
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

// The panel an object belongs to: the one it is already inside, else the nearest.
//
// "Nearest" is measured between centres rather than by edge distance, so an object straddling the
// gap goes to the panel it mostly sits on rather than the one whose edge it happens to overlap by a
// millimetre. The server refuses anything not wholly inside a single panel (`core/panels.panel_of`),
// so this is what decides *which* panel the clamp then snaps it into — the editor's job is to make
// that refusal unreachable (§5.4, "impossible to submit an out-of-bounds design").
export function nearestPanel(box: Box, panels: readonly Panel[]): Panel {
  const centreX = box.left + box.width / 2;
  const centreY = box.top + box.height / 2;
  let best = panels[0];
  let bestDistance = Infinity;
  for (const panel of panels) {
    const dx = centreX - (panel.left + panel.width / 2);
    const dy = centreY - (panel.top + panel.height / 2);
    const distance = dx * dx + dy * dy;
    if (distance < bestDistance) {
      bestDistance = distance;
      best = panel;
    }
  }
  return best;
}
