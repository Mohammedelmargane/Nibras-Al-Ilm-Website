// Print-area bounds geometry (SPEC §5.4). Pure box math, decoupled from Fabric so it is
// unit-checkable off-DOM. The caller (StoleCanvas) builds the object's box in canvas-mm space —
// using the T7 shaper's `measureWidth` for Arabic text (Fabric's bbox is ligature-wrong, §5.8-5) —
// and applies the returned delta to snap it back inside the platen. It must be impossible to submit
// an out-of-bounds design, and the server re-checks bounds regardless (Rule 3).

export interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface Bounds {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

// The {dx, dy} to move `box` so it sits fully within `bounds`; {0,0} when already inside. A box
// larger than the bounds in a dimension pins to the start (left/top) edge.
export function clampDelta(box: Box, bounds: Bounds): { dx: number; dy: number } {
  let dx = 0;
  let dy = 0;

  if (box.left < bounds.left) {
    dx = bounds.left - box.left;
  } else if (box.left + box.width > bounds.right) {
    dx = bounds.right - (box.left + box.width);
  }
  if (box.top < bounds.top) {
    dy = bounds.top - box.top;
  } else if (box.top + box.height > bounds.bottom) {
    dy = bounds.bottom - (box.top + box.height);
  }

  // Oversized in a dimension → pin the start edge (there is no fully-inside position).
  if (box.width > bounds.right - bounds.left) {
    dx = bounds.left - box.left;
  }
  if (box.height > bounds.bottom - bounds.top) {
    dy = bounds.top - box.top;
  }

  return { dx, dy };
}

// Whether `box` is entirely inside `bounds` (no snap needed).
export function isWithin(box: Box, bounds: Bounds): boolean {
  const { dx, dy } = clampDelta(box, bounds);
  return dx === 0 && dy === 0;
}
