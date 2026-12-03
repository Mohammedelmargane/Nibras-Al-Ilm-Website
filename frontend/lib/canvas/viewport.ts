// The §14 mobile viewport: how big the canvas element is, and where the pinch put the view.
//
// **Everything here is viewport-only, and that is the point (Hard Rule 6 / §5.4).** 1 canvas unit
// is 1 mm and object coordinates are print-area-relative — the exact space the server validator
// bounds-checks. Display scale, padding, pinch-zoom and two-finger pan are all expressed as a
// Fabric viewport matrix, which is applied at paint time and never written back into an object. So
// `canvas.toJSON()` is byte-identical across a zoom, by construction rather than by discipline:
// every function below returns `[z, 0, 0, z, tx, ty]` — uniform scale, no skew, no rotation — and
// a matrix of that shape has nowhere to record a moved object even if it wanted to.
//
// It lives in `lib/` as pure functions, not inside `StoleCanvas`, for the reason CONVENTIONS §3
// gives for `bounds.ts`: the arithmetic stays testable off-DOM. `StoleCanvas` reads touches and
// calls `setViewportTransform`; the numbers are decided here.

// Fabric's `TMat2D`, restated so this module does not import the browser-only package (it has to
// stay loadable under vitest's node environment, where `fabric`'s exports map to null).
export type ViewportTransform = [number, number, number, number, number, number];

export type Size = { width: number; height: number };
export type ScreenPoint = { x: number; y: number };

// How far in a pinch may go, as a multiple of the fit scale. Four is what makes a 10 mm run — about
// 13 screen px on a phone at fit — legible enough to place accurately, without letting the customer
// zoom so far that the platen outline leaves the frame entirely and they lose their bearings.
export const MAX_ZOOM_FACTOR = 4;

// **The fit scale is also the minimum zoom.** Pinching further out would shrink the stole inside a
// frame that was sized to hold exactly it, which reads as the canvas breaking rather than as
// zooming; and the §5.4 dashed print area is the thing the customer is aiming at, so it should
// never be smaller than the space available for it.

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

// The mm → px scale at which the whole surface fits the space available, after reserving `padPx`
// screen pixels of margin on each side for the dashed print-area border to be fully visible.
export function fitScale(surfaceMm: Size, availablePx: Size, padPx: number): number {
  const usableWidth = Math.max(1, availablePx.width - padPx * 2);
  const usableHeight = Math.max(1, availablePx.height - padPx * 2);
  if (!(surfaceMm.width > 0) || !(surfaceMm.height > 0)) return 1;
  return Math.min(usableWidth / surfaceMm.width, usableHeight / surfaceMm.height);
}

// The canvas element's own size, and the scale that produced it.
//
// **The pad is taken out of the space available, not added on top of it**, which is the fix for the
// defect this task closes: the old fixed `MAX_DISPLAY_WIDTH` produced an element up to 384 px wide
// and handed it to a 328 px content box on a 360 px phone, so the page scrolled sideways. Sizing
// from what the wrapper actually measures means the element can never be wider than its container.
export function fitCanvas(
  surfaceMm: Size,
  availablePx: Size,
  padPx: number,
): { width: number; height: number; scale: number } {
  const scale = fitScale(surfaceMm, availablePx, padPx);
  return {
    width: surfaceMm.width * scale + padPx * 2,
    height: surfaceMm.height * scale + padPx * 2,
    scale,
  };
}

// Hold the view inside the frame: content larger than the frame may be panned but not dragged off
// it, content smaller than the frame is centred. Applied after every gesture frame, so there is no
// state in which the stole can be flicked out of sight.
export function clampPan(
  vt: ViewportTransform,
  surfaceMm: Size,
  canvasPx: Size,
  padPx: number,
): ViewportTransform {
  const zoom = vt[0];
  const axis = (translate: number, contentPx: number, framePx: number): number => {
    const available = framePx - padPx * 2;
    if (contentPx <= available) return padPx + (available - contentPx) / 2;
    return clamp(translate, framePx - padPx - contentPx, padPx);
  };
  return [
    zoom,
    0,
    0,
    zoom,
    axis(vt[4], surfaceMm.width * zoom, canvasPx.width),
    axis(vt[5], surfaceMm.height * zoom, canvasPx.height),
  ];
}

// The identity view: everything visible, centred, at the fit scale.
export function fitTransform(
  scale: number,
  surfaceMm: Size,
  canvasPx: Size,
  padPx: number,
): ViewportTransform {
  return clampPan([scale, 0, 0, scale, padPx, padPx], surfaceMm, canvasPx, padPx);
}

// Whether a view is still the fit view — what the "reset" control keys off, so it is offered only
// once there is something to reset. A small tolerance because a pinch lands on fractional scales.
export function isFitted(vt: ViewportTransform, fitScaleValue: number): boolean {
  return Math.abs(vt[0] - fitScaleValue) < 1e-3;
}

export interface Gesture {
  // The viewport transform at the moment the second finger landed. Every frame is computed from
  // this, not from the previous frame, so rounding cannot accumulate over a long gesture.
  start: ViewportTransform;
  // Distance between the two touches, in screen px, at gesture start and now.
  startDistance: number;
  distance: number;
  // Midpoint between the two touches, in canvas-element px, at gesture start and now.
  startCentre: ScreenPoint;
  centre: ScreenPoint;
}

export interface ViewportLimits {
  // The scale at which the whole surface fits — the minimum zoom.
  fitScale: number;
  surfaceMm: Size;
  canvasPx: Size;
  padPx: number;
  maxZoomFactor?: number;
}

// One frame of a two-finger gesture.
//
// **Pinch and pan are the same operation here.** The scene point under the pinch midpoint is held
// under the midpoint as it moves, so fingers that spread without moving are a pure zoom, a midpoint
// that travels without spreading is a pure pan, and the ordinary gesture — which is always a bit of
// both — needs no arbitration between two handlers. §14 asks for pinch-zoom *and* drag; this is one
// function for both.
//
// Zoom is clamped to [fit, fit × MAX_ZOOM_FACTOR] and the *clamped* ratio is what anchors the
// translation, so a pinch that runs past a stop keeps panning smoothly instead of sticking.
export function gestureTransform(gesture: Gesture, limits: ViewportLimits): ViewportTransform {
  const { start, startDistance, distance, startCentre, centre } = gesture;
  const { fitScale: minZoom, surfaceMm, canvasPx, padPx } = limits;
  const maxZoom = Math.max(minZoom, minZoom * (limits.maxZoomFactor ?? MAX_ZOOM_FACTOR));

  const startZoom = start[0];
  const usable =
    Number.isFinite(startDistance) &&
    Number.isFinite(distance) &&
    startDistance > 0 &&
    distance > 0 &&
    startZoom > 0;
  const ratio = usable ? distance / startDistance : 1;
  const zoom = clamp(startZoom * ratio, minZoom, maxZoom);
  // The ratio actually applied, which is `ratio` only while the pinch is inside the stops.
  const applied = startZoom > 0 ? zoom / startZoom : 1;

  const next: ViewportTransform = [
    zoom,
    0,
    0,
    zoom,
    centre.x - applied * (startCentre.x - start[4]),
    centre.y - applied * (startCentre.y - start[5]),
  ];
  return clampPan(next, surfaceMm, canvasPx, padPx);
}

// The midpoint and separation of two touch points, in the coordinate space the caller passes in
// (`StoleCanvas` converts to canvas-element px against the element's bounding rect first).
export function touchSpan(
  a: ScreenPoint,
  b: ScreenPoint,
): { centre: ScreenPoint; distance: number } {
  return {
    centre: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 },
    distance: Math.hypot(b.x - a.x, b.y - a.y),
  };
}
