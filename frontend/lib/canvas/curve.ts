// The §5.7 text arc — the editor half of a formula the server also holds.
//
// **The frontend twin of `backend/app/services/render/curve.py`.** A curved text object carries a
// `curvature` percentage and nothing else (phase-5 T7); Fabric needs an actual `Path` to draw the
// letters along, and this builds it. The server ignores the path Fabric then serializes and
// re-derives the same arc from the same two numbers — the same Rule-3 shape as clip art, where the
// canvas carries a `clipArtId` and the server re-resolves the geometry from the row. Change the
// formula here, change it there; `backend/tests/test_curve.py` reads this file and asserts the
// shared constants match.
//
// **Latin only** (§5.8 item 4, ADR-001). Curved Arabic is not demanded (phase-5 Q1, product owner
// 2026-08-24), so there is no branch for it here or anywhere else — the gating lives in the tool
// and on the canvas, and the server rejects it outright.
//
// Geometry, with `L` the arc length, `c` the curvature and the apex at the origin (mm, y-down):
//
//     θ = (c / 100) · π      |θ| ≤ π       c = 0 → no arc at all
//     R = L / θ              signed: θ < 0 dips (∪), θ > 0 arches (∩)
//     φ(s) = s/R − θ/2       s ∈ [0, L], the arc distance from the start
//     P(s) = (R·sin φ, R·(1 − cos φ))
//     tangent angle at s = φ(s)
//
// `L` is the **textbox's own width**. Fabric walks a text path by arc distance, so making the
// length the box width means both tiers derive the same arc from a number already in the payload —
// no `measureText`/harfbuzz parity question enters the geometry at all.

// The curve control's range, as a signed percentage. The twin is `MAX_CURVATURE` in
// `backend/app/core/fabric.py`. Geometry, not a business rule — Rule 4 governs colours, methods and
// prices, all of which remain DB rows.
export const MAX_CURVATURE = 100;

// The half turn ±100 % describes — the point past which text starts to run back over itself, so
// the natural end of the control's travel.
const MAX_SWEEP_RAD = Math.PI;

// A circular arc segment is approximated to within ~0.02 % of its radius by one cubic per quarter
// turn, which is far below a millimetre at any size a stole is printed at. Splitting at 90° also
// keeps every segment's control polygon well-conditioned.
const MAX_SEGMENT_RAD = Math.PI / 2;

export type ArcPoint = { x: number; y: number; angle: number };

// The signed sweep a curvature describes, in radians; 0 when the text is straight.
function sweepOf(curvature: number): number {
  const clamped = Math.max(-MAX_CURVATURE, Math.min(MAX_CURVATURE, curvature));
  return Number.isFinite(clamped) ? (clamped / MAX_CURVATURE) * MAX_SWEEP_RAD : 0;
}

// Whether a text object with this curvature and box width is curved at all. Straight is the
// *absence* of a path, never a very large radius: a straight object must keep taking Fabric's
// ordinary layout, which is also what makes the server render byte-identical to before curves.
export function isCurved(widthMm: number, curvature: number): boolean {
  return widthMm > 0 && sweepOf(curvature) !== 0;
}

// The point and tangent at `distanceMm` along the arc, in the arc's own frame (apex at the origin).
// Returns null when there is no arc.
export function arcPointAt(
  widthMm: number,
  curvature: number,
  distanceMm: number,
): ArcPoint | null {
  const sweep = sweepOf(curvature);
  if (widthMm <= 0 || sweep === 0) return null;
  const radius = widthMm / sweep;
  const phi = distanceMm / radius - sweep / 2;
  return { x: radius * Math.sin(phi), y: radius * (1 - Math.cos(phi)), angle: phi };
}

// The arc as an SVG path `d` string for `new fabric.Path(...)`, in millimetres.
//
// **Cubics, not an `A` command.** Fabric converts arcs to Béziers on parse and the server would
// have to reproduce that conversion to agree; emitting the curves directly means both tiers see
// the geometry this file chose. Returns null for a straight object — the caller clears `path`.
export function arcPathD(widthMm: number, curvature: number): string | null {
  const sweep = sweepOf(curvature);
  if (widthMm <= 0 || sweep === 0) return null;

  const radius = widthMm / sweep;
  const segments = Math.max(1, Math.ceil(Math.abs(sweep) / MAX_SEGMENT_RAD));
  const step = sweep / segments;
  // The standard circular-arc Bézier constant: control points sit `k·R` along each endpoint's
  // tangent, with k = 4/3·tan(Δ/4).
  const k = (4 / 3) * Math.tan(step / 4) * radius;

  const at = (phi: number) => ({ x: radius * Math.sin(phi), y: radius * (1 - Math.cos(phi)) });
  // The unit tangent at φ is (cos φ, sin φ) — the same fact that makes `s` a true arc length.
  const tangent = (phi: number) => ({ x: Math.cos(phi), y: Math.sin(phi) });

  const start = -sweep / 2;
  const head = at(start);
  const parts = [`M ${fmt(head.x)} ${fmt(head.y)}`];
  for (let i = 0; i < segments; i += 1) {
    const from = start + step * i;
    const to = from + step;
    const p0 = at(from);
    const p1 = at(to);
    const t0 = tangent(from);
    const t1 = tangent(to);
    parts.push(
      `C ${fmt(p0.x + t0.x * k)} ${fmt(p0.y + t0.y * k)}` +
        ` ${fmt(p1.x - t1.x * k)} ${fmt(p1.y - t1.y * k)}` +
        ` ${fmt(p1.x)} ${fmt(p1.y)}`,
    );
  }
  return parts.join(" ");
}

// Enough precision that the rounding is far below a printed micron, without an unreadable path.
function fmt(value: number): string {
  return Number(value.toFixed(4)).toString();
}

// ---------------------------------------------------------------------------------------------
// The curved object's real extent, for the §5.4 clamp
// ---------------------------------------------------------------------------------------------

// One entry of Fabric's `Text#__charBounds` once a path is set: where the grapheme was anchored,
// relative to the **object's centre**, and the tangent it was turned by (`_setGraphemeOnPath`).
export type PlacedGrapheme = {
  renderLeft: number;
  renderTop: number;
  angle: number;
  width: number;
};

export type LocalBox = { left: number; top: number; width: number; height: number };

// The ink a curved text object really occupies, in the object's own units, **relative to its
// centre** — the union of each grapheme's box turned to its own tangent.
//
// Fabric's `width`/`height` for a text object are computed from the flat text and never account for
// the path (`initDimensions` ignores it), so `getScaledWidth()` reports a box the curved letters
// have long since left. Taking the placement from Fabric's own `__charBounds` rather than
// re-deriving it here means the clamp measures exactly what is on screen, and keeps this file's
// copy of the maths down to generating the arc.
//
// `ascent`/`descent` are the **face's** vertical metrics, not this string's, so the box has room
// for a descender or tashkeel the current text happens not to contain — the same conservative
// choice `StoleCanvas`'s flat `textHeight` makes, and the reason the editor's box stays a little
// more generous than the server's measured ink (anything the editor allows, the server accepts).
export function curvedInkBox(
  graphemes: readonly PlacedGrapheme[],
  ascent: number,
  descent: number,
): LocalBox | null {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;

  for (const grapheme of graphemes) {
    const cos = Math.cos(grapheme.angle);
    const sin = Math.sin(grapheme.angle);
    const half = grapheme.width / 2;
    // The grapheme is drawn with its left edge at −width/2 and its baseline at y = 0, then turned.
    for (const [x, y] of [
      [-half, -ascent],
      [half, -ascent],
      [half, descent],
      [-half, descent],
    ] as const) {
      const rx = grapheme.renderLeft + x * cos - y * sin;
      const ry = grapheme.renderTop + x * sin + y * cos;
      if (rx < minX) minX = rx;
      if (rx > maxX) maxX = rx;
      if (ry < minY) minY = ry;
      if (ry > maxY) maxY = ry;
    }
  }

  if (minX === Infinity) return null;
  return { left: minX, top: minY, width: maxX - minX, height: maxY - minY };
}
