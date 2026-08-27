// Print-area bounds geometry (SPEC §5.4). Pure box math, decoupled from Fabric so it is
// unit-checkable off-DOM. The caller (StoleCanvas) builds the object's box in canvas-mm space —
// where `ShapedTextbox` has already made Fabric's own width the shaped one (§5.8-5), and its height
// the face's real ascent + descent rather than an em-box estimate of it —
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

// The axis-aligned box a local box occupies after rotating `angleDeg` about its own (left, top)
// corner — the pivot `render/scene._placement` uses server-side
// (`translate(left, top) · rotate(angle) · scale(...)`), so both tiers agree where an object sits.
//
// This is not a refinement, it is the difference between a correct clamp and a broken one. Fabric's
// `getScaledWidth()`/`getScaledHeight()` come from `_getTransformedDimensions()`, which applies
// scale, skew and strokeWidth but **never `angle`** — and `left`/`top` under the default top-left
// origin is the rotation *pivot*, not the visual corner. So a rotated object's untouched box reports
// the same extent at 0° and 90° while its real ink swings far outside the platen. Rotated text is
// the common case on a stole (side prints), so the clamp has to turn the box before measuring it.
export function rotatedBounds(box: Box, angleDeg: number): Box {
  if (!angleDeg) return box;
  const theta = (angleDeg * Math.PI) / 180;
  const cos = Math.cos(theta);
  const sin = Math.sin(theta);
  // The local box's four corners relative to the pivot, turned by `theta` (canvas axes are y-down,
  // which is why this is a plain rotation and not a mirrored one).
  const corners: ReadonlyArray<readonly [number, number]> = [
    [0, 0],
    [box.width, 0],
    [box.width, box.height],
    [0, box.height],
  ];
  const xs = corners.map(([x, y]) => x * cos - y * sin);
  const ys = corners.map(([x, y]) => x * sin + y * cos);
  const minX = Math.min(...xs);
  const minY = Math.min(...ys);

  return {
    left: box.left + minX,
    top: box.top + minY,
    width: Math.max(...xs) - minX,
    height: Math.max(...ys) - minY,
  };
}

// The {dx, dy} to move `box` so it sits fully within `bounds`; {0,0} when already inside. A box
// larger than the bounds in a dimension pins to the start (left/top) edge. `box` must already be
// axis-aligned — pass a rotated object through `rotatedBounds` first.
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
