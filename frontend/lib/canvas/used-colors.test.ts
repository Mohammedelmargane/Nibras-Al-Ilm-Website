import { describe, expect, it } from "vitest";

import { deriveUsedColors, type CanvasLike, type CanvasObjectLike } from "./used-colors";

// The §5.1 "colours used" derivation. It has to count colours the same way the server's
// `_check_vinyl_colors` does, because it drives the press-pass counter and the colour-cap warning —
// if the UI counts fewer colours than the validator enforces, a customer hits the cap with no
// warning and the quote fails instead.

const canvasOf = (...objects: CanvasObjectLike[]): CanvasLike => ({ getObjects: () => objects });

describe("deriveUsedColors", () => {
  it("collects distinct fills in first-seen order", () => {
    expect(
      deriveUsedColors(canvasOf({ fill: "#c9a227" }, { fill: "#ffffff" }, { fill: "#c9a227" })),
    ).toEqual(["#c9a227", "#ffffff"]);
  });

  it("collapses case, matching the server's case-insensitive vinyl match", () => {
    expect(deriveUsedColors(canvasOf({ fill: "#ABCDEF" }, { fill: "#abcdef" }))).toEqual([
      "#abcdef",
    ]);
  });

  it("ignores scaffolding — the backdrop and print-area guide are not design content (Rule 1)", () => {
    expect(
      deriveUsedColors(
        canvasOf({ fill: "#111111", excludeFromExport: true }, { fill: "#ffffff" }),
      ),
    ).toEqual(["#ffffff"]);
  });

  it("ignores non-string fills (gradients/patterns are not printable colours)", () => {
    expect(deriveUsedColors(canvasOf({ fill: null }, { fill: {} }, { fill: "#ffffff" }))).toEqual([
      "#ffffff",
    ]);
  });

  // --- Text stroke (T6): a painted stroke is its own cut layer ---------------

  it("counts a painted stroke as its own colour", () => {
    // A stroked letter is two cut layers, so the stroke is stock-checked and costs a press pass.
    expect(
      deriveUsedColors(canvasOf({ fill: "#ffffff", stroke: "#c9a227", strokeWidth: 2 })),
    ).toEqual(["#ffffff", "#c9a227"]);
  });

  it("ignores a stroke colour with no width — Fabric paints nothing, so it is not a layer", () => {
    expect(
      deriveUsedColors(canvasOf({ fill: "#ffffff", stroke: "#c9a227", strokeWidth: 0 })),
    ).toEqual(["#ffffff"]);
  });

  it("ignores a stroke width with no colour", () => {
    expect(deriveUsedColors(canvasOf({ fill: "#ffffff", strokeWidth: 3 }))).toEqual(["#ffffff"]);
  });

  it("collapses a stroke that matches a fill into one colour", () => {
    // One vinyl colour is one cut file and one press pass, however many objects use it.
    expect(
      deriveUsedColors(canvasOf({ fill: "#ffffff", stroke: "#FFFFFF", strokeWidth: 2 })),
    ).toEqual(["#ffffff"]);
  });
});
