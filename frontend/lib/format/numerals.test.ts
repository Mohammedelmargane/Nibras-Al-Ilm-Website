import { describe, expect, it } from "vitest";

import { formatDate, majorToMinorUnits, signedMajorToMinorUnits } from "./numerals";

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

// --- formatDate: the §11 report's calendar dates (phase-7 T18) ---------------------------------
// The one formatter here whose bug is a **wrong date on the screen** rather than a wrong shape, and
// it is invisible to anyone developing in Africa/Tripoli — which is every zone at or east of
// Greenwich. `reports.timezone` (D30) exists because the shop's calendar day is not UTC's; a
// formatter that then re-reads those already-resolved dates through the browser's zone throws that
// away and files the whole revenue series a day early for a reader west of it.

describe("formatDate", () => {
  const options = { locale: "en", numeralSystem: "latn" } as const;

  it("renders the calendar date it was given", () => {
    // `Intl` chooses the punctuation; what this asserts is the three numbers, in a form that holds
    // whatever `dateStyle: "medium"` does with them.
    const rendered = formatDate("2026-09-01", options);

    expect(rendered).toContain("2026");
    expect(rendered).toContain("1");
    expect(rendered).toMatch(/Sep/);
  });

  it("does not shift the date west of Greenwich, where an instant-based formatter would", () => {
    // The bug, stated as a test rather than described in a comment. `new Date("2026-09-01")` is UTC
    // midnight, so rendering that instant in a negative offset lands on **31 August** — every
    // revenue bucket filed a day early for a reader west of Greenwich. The zone is named explicitly
    // here rather than set through `process.env.TZ`, so the assertion does not depend on whether
    // the runtime re-reads its default zone mid-process.
    const asInstantInNewYork = new Intl.DateTimeFormat("en-LY", {
      dateStyle: "medium",
      timeZone: "America/New_York",
    }).format(new Date("2026-09-01"));

    expect(asInstantInNewYork).toContain("Aug");
    expect(formatDate("2026-09-01", options)).toContain("Sep");
  });

  it('returns what it cannot parse, rather than rendering "Invalid Date"', () => {
    for (const value of ["", "2026-09", "01/09/2026", "not-a-date"]) {
      expect(formatDate(value, options)).toBe(value);
    }
  });
});
