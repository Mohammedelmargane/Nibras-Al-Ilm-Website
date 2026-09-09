import { describe, expect, it } from "vitest";

import { majorToMinorUnits, signedMajorToMinorUnits } from "./numerals";

// Only the signed parse is covered here, because it is the only one with a branch of its own:
// `majorToMinorUnits` is exercised on every admin price field and by the §4 backend contract it
// mirrors. `price_delta` is the one money field whose schema is signed
// (`schemas/admin_catalogue`), and a variant priced below its product's base is a real case — a
// smaller printed size. Before this helper existed, typing "-5" into that field parsed to `NaN`,
// which `JSON.stringify` writes as `null` and the API answers 422 to: a refusal with nothing on the
// screen explaining it.

// The scale is `NEXT_PUBLIC_CURRENCY_MINOR_UNIT_SCALE`, defaulting to 1000 (§2). Derived from the
// module under test rather than written as a literal, so a shop on a two-decimal currency still
// reads these as statements about the sign.
const ONE_MAJOR = majorToMinorUnits("1");

describe("signedMajorToMinorUnits", () => {
  it("parses a positive value exactly as the unsigned helper does", () => {
    for (const value of ["0", "1", "12.5", "0.001"]) {
      expect(signedMajorToMinorUnits(value)).toBe(majorToMinorUnits(value));
    }
  });

  it("carries a leading minus onto the parsed magnitude", () => {
    expect(signedMajorToMinorUnits("-1")).toBe(-ONE_MAJOR);
    expect(signedMajorToMinorUnits(" -12.5 ")).toBe(-majorToMinorUnits("12.5"));
  });

  it("never produces negative zero", () => {
    expect(Object.is(signedMajorToMinorUnits("-0"), 0)).toBe(true);
    expect(Object.is(signedMajorToMinorUnits("-0.000"), 0)).toBe(true);
  });

  it("still refuses what is not a decimal, so a bad field stays out of the payload", () => {
    for (const value of ["", "-", "--1", "1-", "abc", "-abc"]) {
      expect(signedMajorToMinorUnits(value)).toBeNaN();
    }
  });

  it("leaves the unsigned helper non-negative", () => {
    // The other money fields are validated `ge=0` server-side; a minus typed into one of them
    // should stay NaN and never reach the wire.
    expect(majorToMinorUnits("-1")).toBeNaN();
  });
});
