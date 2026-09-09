import { describe, expect, it } from "vitest";

import { fillRevenueBuckets, methodShares, revenueBars, shiftDate } from "./reports";
import type { MethodMix, RevenueBucket } from "../api/reports";

// The §11 dashboard's three pieces of view arithmetic (phase-7 T18). What is worth pinning here is
// not that division works — it is the three answers that are easy to get confidently wrong:
//
//  1. an empty period must scale to **zero**, not to `NaN`, because `NaN%` in a CSS height renders
//     a full bar and a shop with no sales would see its best-looking chart;
//  2. the method mix shares against **its own rows**, never against the revenue total beside it,
//     which excludes nothing and therefore never matches;
//  3. the preset dates are UTC calendar arithmetic, so the shop's "today" — resolved server-side in
//     `reports.timezone` — survives a browser in any zone;
//  4. the empty periods go back into the series before it is drawn, on a grid taken from the
//     payload rather than from a second copy of Postgres' week rule.

function bucket(overrides: Partial<RevenueBucket> = {}): RevenueBucket {
  return { start: "2026-09-01", revenue: 100_000, orders: 2, ...overrides };
}

function mix(overrides: Partial<MethodMix> = {}): MethodMix {
  return { method: "vinyl", revenue: 100_000, units: 4, ...overrides };
}

describe("revenueBars", () => {
  it("scales every bucket against the tallest one, which reaches full height", () => {
    const bars = revenueBars([
      bucket({ start: "2026-09-01", revenue: 25_000 }),
      bucket({ start: "2026-09-02", revenue: 100_000 }),
      bucket({ start: "2026-09-03", revenue: 50_000 }),
    ]);

    expect(bars.map((bar) => bar.ratio)).toEqual([0.25, 1, 0.5]);
  });

  it("scales against the peak and not the total, so a long flat series is still readable", () => {
    // Thirty equal days: against the total each bar would be 1/30 of the box and the series would
    // read as empty. Against the peak they are all full height, which is what "flat" looks like.
    const flat = Array.from({ length: 30 }, (_, day) =>
      bucket({ start: `2026-09-${String(day + 1).padStart(2, "0")}`, revenue: 10_000 }),
    );

    expect(revenueBars(flat).every((bar) => bar.ratio === 1)).toBe(true);
  });

  it("gives a period with no revenue a zero ratio rather than NaN", () => {
    const bars = revenueBars([
      bucket({ revenue: 0, orders: 0 }),
      bucket({ start: "2026-09-02", revenue: 0, orders: 0 }),
    ]);

    expect(bars.map((bar) => bar.ratio)).toEqual([0, 0]);
    expect(bars.every((bar) => Number.isFinite(bar.ratio))).toBe(true);
  });

  it("carries every bucket through untouched — the figures are the server's", () => {
    const source = bucket({ revenue: 77_000, orders: 3 });

    expect(revenueBars([source])[0]).toMatchObject({
      start: source.start,
      revenue: 77_000,
      orders: 3,
    });
  });

  it("has nothing to scale for an empty series", () => {
    expect(revenueBars([])).toEqual([]);
  });
});

describe("methodShares", () => {
  it("shares each method against the sum of the mix, adding up to one", () => {
    const shares = methodShares([
      mix({ method: "vinyl", revenue: 75_000 }),
      mix({ method: "sublimation", revenue: 25_000 }),
    ]);

    expect(shares.map((row) => row.share)).toEqual([0.75, 0.25]);
    expect(shares.reduce((sum, row) => sum + row.share, 0)).toBe(1);
  });

  it("does not know the revenue total exists, so shipping cannot shrink the mix", () => {
    // The order that produced these lines also carried shipping, so `revenue.total` is larger than
    // the mix. Sharing against that number would render 60% + 20% and look like a missing slice.
    const shares = methodShares([
      mix({ method: "vinyl", revenue: 60_000 }),
      mix({ method: "sublimation", revenue: 20_000 }),
    ]);

    expect(shares.map((row) => row.share)).toEqual([0.75, 0.25]);
  });

  it("shares an all-zero mix out as zero rather than NaN", () => {
    const shares = methodShares([mix({ revenue: 0, units: 0 })]);

    expect(shares[0].share).toBe(0);
  });

  it("has nothing to share for an empty mix", () => {
    expect(methodShares([])).toEqual([]);
  });
});

describe("shiftDate", () => {
  it("moves back by whole days for a preset window", () => {
    // "the last 7 days ending 2026-09-10" is 4 September to 10 September — seven inclusive days,
    // which is the window the backend also reads these bounds as.
    expect(shiftDate("2026-09-10", -6)).toBe("2026-09-04");
  });

  it("crosses a month boundary", () => {
    expect(shiftDate("2026-09-02", -5)).toBe("2026-08-28");
  });

  it("crosses a year boundary", () => {
    expect(shiftDate("2026-01-02", -3)).toBe("2025-12-30");
  });

  it("handles the leap day rather than skipping it", () => {
    expect(shiftDate("2028-03-01", -1)).toBe("2028-02-29");
  });

  it("moves forward too", () => {
    expect(shiftDate("2026-09-10", 1)).toBe("2026-09-11");
  });

  it("is a no-op for zero", () => {
    expect(shiftDate("2026-09-10", 0)).toBe("2026-09-10");
  });

  it("returns a value it cannot read unchanged, rather than inventing one", () => {
    expect(shiftDate("not-a-date", -6)).toBe("not-a-date");
  });
});

describe("fillRevenueBuckets", () => {
  // The report is sparse: `services/reports._revenue` groups paid orders, so a day with no takings
  // produces no row at all. Three sales three weeks apart arrive as three consecutive rows, and a
  // chart drawn from those rows says the sales were consecutive.

  it("puts the empty days back between two that sold", () => {
    const filled = fillRevenueBuckets(
      [
        bucket({ start: "2026-09-01", revenue: 40_000 }),
        bucket({ start: "2026-09-04", revenue: 10_000 }),
      ],
      { from_date: "2026-09-01", to_date: "2026-09-04", granularity: "day" },
    );

    expect(filled.map((b) => b.start)).toEqual([
      "2026-09-01",
      "2026-09-02",
      "2026-09-03",
      "2026-09-04",
    ]);
    expect(filled.map((b) => b.revenue)).toEqual([40_000, 0, 0, 10_000]);
    expect(filled.map((b) => b.orders)).toEqual([2, 0, 0, 2]);
  });

  it("extends to both ends of the range, not just between the sales", () => {
    const filled = fillRevenueBuckets([bucket({ start: "2026-09-03" })], {
      from_date: "2026-09-01",
      to_date: "2026-09-05",
      granularity: "day",
    });

    expect(filled.map((b) => b.start)).toEqual([
      "2026-09-01",
      "2026-09-02",
      "2026-09-03",
      "2026-09-04",
      "2026-09-05",
    ]);
  });

  it("invents no revenue — every bucket it adds is zero, and the total is unchanged", () => {
    const source = [bucket({ start: "2026-09-01", revenue: 40_000, orders: 2 })];
    const filled = fillRevenueBuckets(source, {
      from_date: "2026-09-01",
      to_date: "2026-09-10",
      granularity: "day",
    });

    expect(filled.reduce((sum, b) => sum + b.revenue, 0)).toBe(40_000);
    expect(filled.reduce((sum, b) => sum + b.orders, 0)).toBe(2);
  });

  it("takes the week grid's phase from the payload rather than deciding where a week starts", () => {
    // 2026-09-14 is a Monday, which is where Postgres' `date_trunc('week', …)` puts a bucket. Every
    // step back from it lands on a Monday whatever rule produced it — nothing here knows the rule.
    const filled = fillRevenueBuckets([bucket({ start: "2026-09-14" })], {
      from_date: "2026-09-02", // a Wednesday: its week began on Monday the 31st of August
      to_date: "2026-09-20",
      granularity: "week",
    });

    expect(filled.map((b) => b.start)).toEqual(["2026-08-31", "2026-09-07", "2026-09-14"]);
  });

  it("keeps the leading bucket that contains `from` even though it starts before it", () => {
    // The server would have emitted that bucket for an order on the 2nd; dropping it here would
    // lose that order off the chart while the revenue tile above still counted it.
    const filled = fillRevenueBuckets([bucket({ start: "2026-08-31", revenue: 5_000 })], {
      from_date: "2026-09-02",
      to_date: "2026-09-06",
      granularity: "week",
    });

    expect(filled.map((b) => b.start)).toEqual(["2026-08-31"]);
  });

  it("steps months by the month, not by 30 days", () => {
    const filled = fillRevenueBuckets(
      [bucket({ start: "2026-01-01" }), bucket({ start: "2026-04-01" })],
      { from_date: "2026-01-01", to_date: "2026-04-30", granularity: "month" },
    );

    expect(filled.map((b) => b.start)).toEqual([
      "2026-01-01",
      "2026-02-01",
      "2026-03-01",
      "2026-04-01",
    ]);
  });

  it("crosses a year on the month grid", () => {
    const filled = fillRevenueBuckets([bucket({ start: "2025-11-01" })], {
      from_date: "2025-11-01",
      to_date: "2026-01-31",
      granularity: "month",
    });

    expect(filled.map((b) => b.start)).toEqual(["2025-11-01", "2025-12-01", "2026-01-01"]);
  });

  it("draws nothing for a period that sold nothing, rather than a row of zeroes", () => {
    // There is no bucket to take the grid's phase from, and a chart of an empty month is the empty
    // state — which is what the seeded scratch database is in, so this is the common case first.
    expect(
      fillRevenueBuckets([], {
        from_date: "2026-09-01",
        to_date: "2026-09-30",
        granularity: "day",
      }),
    ).toEqual([]);
  });

  it("falls back to exactly what the server sent if the grid would lose a bucket", () => {
    // A bucket that is not on the derived grid means the phase was wrong. Dropping it would take a
    // day's takings off the chart while the total above it still counted them, so the raw series is
    // returned instead — a less tidy chart, never a chart that is missing money.
    const offGrid = [
      bucket({ start: "2026-09-14" }),
      bucket({ start: "2026-09-16", revenue: 9_000 }),
    ];
    const filled = fillRevenueBuckets(offGrid, {
      from_date: "2026-09-14",
      to_date: "2026-09-20",
      granularity: "week",
    });

    expect(filled).toEqual(offGrid);
  });

  it("survives a malformed bucket start without spinning", () => {
    const filled = fillRevenueBuckets([bucket({ start: "not-a-date" })], {
      from_date: "2026-09-01",
      to_date: "2026-09-30",
      granularity: "day",
    });

    expect(filled).toHaveLength(1);
    expect(filled[0].start).toBe("not-a-date");
  });
});
