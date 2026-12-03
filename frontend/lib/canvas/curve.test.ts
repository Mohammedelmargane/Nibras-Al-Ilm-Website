// The §5.7 text arc, editor half (Phase-5 T7).
//
// Two claims are worth pinning here. First, the `d` string handed to Fabric really is the arc this
// module's formula describes — the server re-derives that arc from `curvature` alone and would
// otherwise be measuring a different curve from the one the customer sees (§5.5). Second,
// `curvedInkBox` really is the ink's extent, because it is what the §5.4 clamp uses in place of a
// Fabric box that knows nothing about the path.

import { beforeAll, describe, expect, it } from "vitest";

import type { GraphemeBBox } from "fabric";

import {
  MAX_CURVATURE,
  arcPathD,
  arcPointAt,
  curvedInkBox,
  isCurved,
  type PlacedGrapheme,
} from "./curve";

const WIDTH = 200;

// Evaluate a cubic Bézier at t.
function cubicAt(
  p0: [number, number],
  p1: [number, number],
  p2: [number, number],
  p3: [number, number],
  t: number,
): [number, number] {
  const u = 1 - t;
  const a = u * u * u;
  const b = 3 * u * u * t;
  const c = 3 * u * t * t;
  const d = t * t * t;
  return [
    a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1],
  ];
}

// Walk an `M …  C …` path and return points along it. Deliberately a real parse of the emitted
// string rather than a look at the numbers that went in — the string is what Fabric consumes.
function pointsOnPath(d: string, perSegment = 40): [number, number][] {
  const numbers = d.match(/-?\d+(?:\.\d+)?/g)?.map(Number) ?? [];
  let cursor: [number, number] = [numbers[0], numbers[1]];
  const points: [number, number][] = [cursor];
  for (let i = 2; i + 5 < numbers.length; i += 6) {
    const p1: [number, number] = [numbers[i], numbers[i + 1]];
    const p2: [number, number] = [numbers[i + 2], numbers[i + 3]];
    const p3: [number, number] = [numbers[i + 4], numbers[i + 5]];
    for (let step = 1; step <= perSegment; step += 1) {
      points.push(cubicAt(cursor, p1, p2, p3, step / perSegment));
    }
    cursor = p3;
  }
  return points;
}

describe("isCurved", () => {
  it("treats straight as the absence of an arc, not a very flat one", () => {
    // The straight object must keep Fabric's ordinary layout, which is what keeps the server's
    // straight-text render byte-identical to what it was before curves existed.
    expect(isCurved(WIDTH, 0)).toBe(false);
    expect(arcPathD(WIDTH, 0)).toBeNull();
    expect(arcPointAt(WIDTH, 0, 10)).toBeNull();
  });

  it("has no arc for a box with no width", () => {
    expect(isCurved(0, 60)).toBe(false);
    expect(arcPathD(0, 60)).toBeNull();
  });
});

describe("arcPointAt", () => {
  it.each([10, 55, 100, -10, -55, -100])("is unit-speed in the arc length (%s%)", (curvature) => {
    // `s` being a true arc length is what lets both tiers step through a run by advances.
    let walked = 0;
    let previous = arcPointAt(WIDTH, curvature, 0)!;
    for (let i = 1; i <= 2000; i += 1) {
      const point = arcPointAt(WIDTH, curvature, (WIDTH * i) / 2000)!;
      walked += Math.hypot(point.x - previous.x, point.y - previous.y);
      previous = point;
    }
    expect(walked).toBeCloseTo(WIDTH, 3);
  });

  it("passes through the origin at its midpoint, running left to right", () => {
    const start = arcPointAt(WIDTH, 80, 0)!;
    const middle = arcPointAt(WIDTH, 80, WIDTH / 2)!;
    const end = arcPointAt(WIDTH, 80, WIDTH)!;
    expect(middle.x).toBeCloseTo(0, 9);
    expect(middle.y).toBeCloseTo(0, 9);
    expect(middle.angle).toBeCloseTo(0, 9);
    expect(start.x).toBeLessThan(0);
    expect(end.x).toBeGreaterThan(0);
  });

  it("arches for a positive curvature and dips for a negative one", () => {
    // y is down (§5.4) and the apex is the origin, so an arch puts its ends *below* the apex.
    expect(arcPointAt(WIDTH, 60, 0)!.y).toBeGreaterThan(0);
    expect(arcPointAt(WIDTH, -60, 0)!.y).toBeLessThan(0);
  });

  it("clamps a curvature past the control's range rather than refusing it", () => {
    expect(arcPointAt(WIDTH, 1000, 50)).toEqual(arcPointAt(WIDTH, MAX_CURVATURE, 50));
    expect(arcPointAt(WIDTH, -1000, 50)).toEqual(arcPointAt(WIDTH, -MAX_CURVATURE, 50));
  });
});

describe("arcPathD", () => {
  it.each([15, 60, 100, -15, -60, -100])(
    "emits the same arc the server re-derives (%s%)",
    (curvature) => {
      // The parity that matters: Fabric draws this `d`, the server draws `arc_for(width,
      // curvature)`, and a divergence here is a print that does not match the proof.
      const points = pointsOnPath(arcPathD(WIDTH, curvature)!);
      const radius = Math.abs(WIDTH / ((curvature / MAX_CURVATURE) * Math.PI));
      const centreY = WIDTH / ((curvature / MAX_CURVATURE) * Math.PI);
      for (const [x, y] of points) {
        // Every point lies on the circle of radius |R| centred at (0, R). The tolerance is the
        // cubic approximation's own: one Bézier per quarter turn is within ~0.03 % of the radius,
        // which on the largest stole panel is a few microns — far below anything a press resolves.
        expect(Math.abs(Math.hypot(x, y - centreY) - radius)).toBeLessThan(radius * 5e-4);
      }
    },
  );

  it("starts and ends exactly where the parameterisation says", () => {
    const points = pointsOnPath(arcPathD(WIDTH, 90)!);
    const start = arcPointAt(WIDTH, 90, 0)!;
    const end = arcPointAt(WIDTH, 90, WIDTH)!;
    expect(points[0][0]).toBeCloseTo(start.x, 3);
    expect(points[0][1]).toBeCloseTo(start.y, 3);
    expect(points[points.length - 1][0]).toBeCloseTo(end.x, 3);
    expect(points[points.length - 1][1]).toBeCloseTo(end.y, 3);
  });

  it("splits a wide sweep into more than one cubic", () => {
    // One cubic per quarter turn keeps the approximation far below a printed millimetre.
    expect((arcPathD(WIDTH, 20)!.match(/C/g) ?? []).length).toBe(1);
    expect((arcPathD(WIDTH, 100)!.match(/C/g) ?? []).length).toBe(2);
  });
});

describe("curvedInkBox", () => {
  it("is null when nothing has been placed", () => {
    expect(curvedInkBox([], 10, 3)).toBeNull();
  });

  it("measures an unrotated grapheme as its own box around the anchor", () => {
    const box = curvedInkBox([{ renderLeft: 0, renderTop: 0, angle: 0, width: 20 }], 30, 8)!;
    expect(box).toEqual({ left: -10, top: -30, width: 20, height: 38 });
  });

  it("turns each grapheme by its own tangent", () => {
    // A quarter turn swaps the box's axes — the whole point of measuring per grapheme rather than
    // taking Fabric's flat box, which reports the same extent at every angle.
    const box = curvedInkBox(
      [{ renderLeft: 0, renderTop: 0, angle: Math.PI / 2, width: 20 }],
      30,
      8,
    )!;
    expect(box.width).toBeCloseTo(38, 9);
    expect(box.height).toBeCloseTo(20, 9);
  });

  it("unions every grapheme, so the arc's reach is the object's extent", () => {
    const box = curvedInkBox(
      [
        { renderLeft: -50, renderTop: 20, angle: 0, width: 10 },
        { renderLeft: 0, renderTop: -40, angle: 0, width: 10 },
        { renderLeft: 50, renderTop: 20, angle: 0, width: 10 },
      ],
      10,
      2,
    )!;
    expect(box.left).toBeCloseTo(-55, 9);
    expect(box.width).toBeCloseTo(110, 9);
    expect(box.top).toBeCloseTo(-50, 9);
    expect(box.height).toBeCloseTo(72, 9);
  });

  it("reaches beyond a flat line of the same text — the reason the clamp needs it", () => {
    const flat = [0, 40, 80, 120, 160].map((left) => ({
      renderLeft: left - 80,
      renderTop: 0,
      angle: 0,
      width: 40,
    }));
    const curved = flat.map((grapheme, index) => {
      const point = arcPointAt(WIDTH, 100, (WIDTH * (index + 0.5)) / flat.length)!;
      return { ...grapheme, renderLeft: point.x, renderTop: point.y, angle: point.angle };
    });
    expect(curvedInkBox(curved, 30, 8)!.height).toBeGreaterThan(
      curvedInkBox(flat, 30, 8)!.height * 2,
    );
  });
});

// ---------------------------------------------------------------------------------------------
// Against real Fabric
// ---------------------------------------------------------------------------------------------

// `StoleCanvas`'s §5.4 clamp reads a curved object's placement straight out of Fabric's
// `__charBounds`, which is the one assumption in this feature that this module cannot check on its
// own: that `renderLeft`/`renderTop` are **object-centre-relative** and that `angle` is the tangent
// (`_setGraphemeOnPath`). It is also the assumption the server's `apex_in` mirrors, so if Fabric
// ever changed it, the editor and the print would part company silently. Exercised through
// `fabric/node`, the same way `shaped-textbox.test.ts` exercises the measurement override —
// `fabric`'s package exports map the `node` condition to `null`, hence the dynamic import.
describe("against fabric's own text-on-path placement", () => {
  type FabricModule = typeof import("fabric/node");
  let fabric: FabricModule;

  beforeAll(async () => {
    fabric = await import("fabric/node");
  });

  // `__charBounds` is populated lazily and `getLineWidth` is its only populator (see
  // `shaped-textbox.test.ts`), which is how Fabric itself reaches it in the cursor path.
  const curvedBox = (curvature: number) => {
    const box = new fabric.Textbox("Nibras", {
      fontSize: 40,
      width: WIDTH,
      fontFamily: "sans-serif",
      splitByGrapheme: true,
    });
    const d = arcPathD(WIDTH, curvature);
    if (d) box.set("path", new fabric.Path(d, { fill: null, stroke: null }));
    box.initDimensions();
    box.getLineWidth(0);
    return box;
  };

  const placed = (box: ReturnType<typeof curvedBox>) =>
    (box.__charBounds ?? [])
      .flat()
      // Fabric appends a zero-width synthetic bound per line for cursor handling; it carries no
      // placement and must not drag the box back toward the object's centre. Written as a type
      // guard rather than a plain predicate because Fabric types all three placement fields
      // optional — a *flat* textbox never writes them — so this is also what turns a
      // `GraphemeBBox` into the `PlacedGrapheme` the §5.4 clamp consumes.
      .filter(
        (grapheme): grapheme is GraphemeBBox & PlacedGrapheme =>
          typeof grapheme.angle === "number" &&
          typeof grapheme.renderLeft === "number" &&
          typeof grapheme.renderTop === "number",
      );

  it("anchors each grapheme on the arc, relative to the object's centre", () => {
    const box = curvedBox(100);
    const graphemes = placed(box);
    expect(graphemes.length).toBeGreaterThan(1);

    // Fabric centres the path's *bounding box* on the object's, so an anchor read back is the arc
    // point less the arc box's own centre — the exact offset `Arc.apex_in` applies server-side.
    const centreY = (arcPointAt(WIDTH, 100, 0)!.y + 0) / 2;
    let travelled = 0;
    for (const grapheme of graphemes) {
      const point = arcPointAt(WIDTH, 100, travelled + grapheme.kernedWidth / 2)!;
      expect(grapheme.renderLeft).toBeCloseTo(point.x, 1);
      expect(grapheme.renderTop).toBeCloseTo(point.y - centreY, 1);
      expect(grapheme.angle).toBeCloseTo(point.angle, 2);
      travelled += grapheme.kernedWidth;
    }
  });

  it("occupies an extent Fabric's own box does not report", () => {
    // The bug this guards: `width`/`height` come from the flat text and never move with the path,
    // so clamping by them would leave real ink off the platen (§5.4).
    const box = curvedBox(100);
    const ink = curvedInkBox(placed(box), 36, 10)!;
    expect(box.height).toBeLessThan(50);
    expect(ink.height).toBeGreaterThan(90);
    expect(ink.width).toBeLessThan(box.width!); // an arched run projects narrower than its box
  });

  it("leaves a straight object with no path and no curved extent", () => {
    const box = curvedBox(0);
    expect(box.path).toBeFalsy();
    // Without a path Fabric writes no placement, so the clamp falls back to the ordinary box.
    expect(placed(box)).toHaveLength(0);
  });
});
