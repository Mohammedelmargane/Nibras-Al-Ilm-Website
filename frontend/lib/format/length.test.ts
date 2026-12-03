import { describe, expect, it } from "vitest";

import { metresToMillimetres, millimetresToMetres } from "./length";

// The metre ⇄ millimetre seam between what the shop types on the restocking screen (§11's "vinyl
// roll remaining length", metres) and what `vinyl_color.stock_length_mm` stores (integer mm). The
// case that matters is the fractional one: remaining vinyl is routinely a part-roll, and a float
// multiply is exactly how a 12.5 m roll becomes 12499.999999999998 mm and then fails an integer
// schema. So these assert exactness, not closeness.

describe("metresToMillimetres", () => {
  it("converts whole metres", () => {
    expect(metresToMillimetres("20")).toBe(20_000);
    expect(metresToMillimetres("0")).toBe(0);
  });

  it("converts a fractional roll exactly, with no float drift", () => {
    // 12.5 * 1000 in floating point is not 12500 by accident — it is here because the fraction is
    // read as an integer count of millimetres rather than multiplied.
    expect(metresToMillimetres("12.5")).toBe(12_500);
    expect(Number.isInteger(metresToMillimetres("12.5"))).toBe(true);
    expect(metresToMillimetres("0.001")).toBe(1);
    expect(metresToMillimetres("1.007")).toBe(1_007);
  });

  it("pads a short fraction rather than misreading its magnitude", () => {
    // "1.5" is one and a half metres — 1500 mm, not 1005.
    expect(metresToMillimetres("1.5")).toBe(1_500);
    expect(metresToMillimetres("1.05")).toBe(1_050);
  });

  it("truncates precision finer than a millimetre", () => {
    expect(metresToMillimetres("1.0009")).toBe(1_000);
    expect(metresToMillimetres("2.99999")).toBe(2_999);
  });

  it("tolerates the shapes a number input can hand over", () => {
    expect(metresToMillimetres(" 7 ")).toBe(7_000);
    expect(metresToMillimetres("7.")).toBe(7_000);
    expect(metresToMillimetres(".5")).toBe(500);
  });

  it("yields NaN for anything that is not a non-negative decimal", () => {
    // The form's own (required, min=0) input excludes these; the parser refuses rather than
    // coercing, so a bad value can never reach the wire as a plausible-looking number.
    expect(metresToMillimetres("")).toBeNaN();
    expect(metresToMillimetres("-3")).toBeNaN();
    expect(metresToMillimetres("abc")).toBeNaN();
    expect(metresToMillimetres("1.2.3")).toBeNaN();
  });
});

describe("millimetresToMetres", () => {
  it("is the inverse for every value the parser produces", () => {
    for (const metres of ["0", "0.001", "1.5", "12.5", "20", "1.007"]) {
      expect(String(millimetresToMetres(metresToMillimetres(metres)))).toBe(String(Number(metres)));
    }
  });

  it("renders stored millimetres as metres", () => {
    expect(millimetresToMetres(20_000)).toBe(20);
    expect(millimetresToMetres(12_500)).toBe(12.5);
    expect(millimetresToMetres(0)).toBe(0);
  });
});
