import { describe, expect, it } from "vitest";

import {
  coloursForStyle,
  colourById,
  findPair,
  isAvailable,
  pairOfStole,
  styleById,
  styleLayoutOf,
  type Catalogue,
} from "./catalogue";

// The style x colour matrix (SPEC §5.1, §4; product owner 2026-08-28). Availability is the presence
// of a cell — there is no flag to fall out of step — so every assertion here is about which pairs
// exist, not about a rule someone has to keep in sync.

const panel = {
  role: "LEFT",
  print_area_width_mm: 250,
  print_area_height_mm: 1600,
  orientation: "ALONG_LENGTH",
  line_policy: "SINGLE_LINE_AUTOFIT",
  default_align: "start",
};

const style = (id: number, code: string) => ({
  id,
  code,
  name: code,
  panel_gap_mm: 40,
  cross_align: "TOP",
  panels: [panel],
});

const colour = (id: number, name: string) => ({
  id,
  name,
  hex: "#111111",
  fabric_type: "polyester",
  allowed_methods: ["vinyl"],
});

// Black in every cut; Maroon in STANDARD only — the hole the seeded catalogue also has.
const CATALOGUE: Catalogue = {
  styles: [style(1, "STANDARD"), style(2, "THREE_PLACE"), style(3, "AMERICAN")],
  colours: [colour(10, "Black"), colour(11, "Maroon")],
  stoles: [
    { id: 100, style_id: 1, colour_id: 10, base_price: 120_000 },
    { id: 101, style_id: 2, colour_id: 10, base_price: 150_000 },
    { id: 102, style_id: 3, colour_id: 10, base_price: 100_000 },
    { id: 103, style_id: 1, colour_id: 11, base_price: 130_000 },
  ],
};

describe("findPair", () => {
  it("resolves a pair the shop sells to the id a quote names", () => {
    expect(findPair(CATALOGUE, 2, 10)?.id).toBe(101);
    // Price rides the pair: the same fabric costs differently in a different cut.
    expect(findPair(CATALOGUE, 3, 10)?.base_price).toBe(100_000);
    expect(findPair(CATALOGUE, 1, 10)?.base_price).toBe(120_000);
  });

  it("returns nothing for a pair the shop does not sell", () => {
    expect(findPair(CATALOGUE, 3, 11)).toBeUndefined();
    expect(findPair(CATALOGUE, null, 10)).toBeUndefined();
  });
});

describe("isAvailable", () => {
  it("is exactly whether a cell exists", () => {
    expect(isAvailable(CATALOGUE, 1, 11)).toBe(true);
    // Maroon is not cut as an American band, so the swatch greys out rather than disappearing.
    expect(isAvailable(CATALOGUE, 3, 11)).toBe(false);
  });
});

describe("coloursForStyle", () => {
  it("lists only the colours a cut is offered in, in catalogue order", () => {
    expect(coloursForStyle(CATALOGUE, 1).map((c) => c.name)).toEqual(["Black", "Maroon"]);
    expect(coloursForStyle(CATALOGUE, 3).map((c) => c.name)).toEqual(["Black"]);
  });

  it("is empty for a style with no offerings, so the picker can say so", () => {
    expect(coloursForStyle(CATALOGUE, 99)).toEqual([]);
  });
});

describe("pairOfStole", () => {
  it("splits a saved design's stole id back into the two pickers", () => {
    // A design is saved against the pair's id; resume has to restore both halves from it.
    expect(pairOfStole(CATALOGUE, 101)).toEqual({ styleId: 2, colourId: 10 });
    expect(pairOfStole(CATALOGUE, 999)).toBeUndefined();
  });
});

describe("lookups", () => {
  it("finds a style and a colour by id", () => {
    expect(styleById(CATALOGUE, 2)?.code).toBe("THREE_PLACE");
    expect(colourById(CATALOGUE, 11)?.name).toBe("Maroon");
    expect(styleById(CATALOGUE, null)).toBeUndefined();
  });
});

describe("styleLayoutOf", () => {
  it("turns a style row into the layout the canvas draws", () => {
    // The one mapping from catalogue row to print-area geometry, shared by the editor canvas, the
    // style-switch plan and the §7 per-row preview — so all three draw the same platen.
    expect(styleLayoutOf(style(1, "STANDARD"))).toEqual({
      panels: [
        {
          role: "LEFT",
          widthMm: 250,
          heightMm: 1600,
          orientation: "ALONG_LENGTH",
          linePolicy: "SINGLE_LINE_AUTOFIT",
          defaultAlign: "start",
        },
      ],
      gapMm: 40,
      crossAlign: "TOP",
    });
  });
});
