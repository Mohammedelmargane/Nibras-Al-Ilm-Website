import type { MethodMix, ReportGranularity, ReportRange, RevenueBucket } from "../api/reports";

// What the §11 reporting dashboard has to work out for itself, extracted and tested — the way
// `./inventory` holds the low-stock banner's flattening.
//
// **None of this is arithmetic on money.** Every figure the screen shows is a frozen server integer
// (Rule 2); what is computed here is *how tall a bar is* and *how wide a share bar is*, which are
// properties of the drawing and not of the report. No total is re-summed, no average is re-divided,
// and nothing here is ever rendered as a number — the ratios drive CSS percentages only.

/**
 * Step a bucket start by whole grains, staying on the grid the server put it on.
 *
 * `day` and `week` are plain day arithmetic. `month` moves the month and pins day 1, which is where
 * `date_trunc('month', …)` puts every bucket start — so this can only ever land on a real bucket
 * start, never on the 31st of a month that has 30 days.
 */
// More grains than `reports.max_range_days` can hold at the finest grain, so a well-formed range
// never reaches it and a malformed date ends the series instead of spinning on it.
const MAX_BUCKETS = 4_000;

function stepBucket(start: string, grain: ReportGranularity, steps: number): string {
  if (grain === "day") {
    return shiftDate(start, steps);
  }
  if (grain === "week") {
    return shiftDate(start, steps * 7);
  }
  const match = /^(\d{4})-(\d{2})-\d{2}$/.exec(start);
  if (!match) {
    return start;
  }
  const at = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1 + steps, 1));
  return at.toISOString().slice(0, 10);
}

/**
 * Put the empty periods back into a revenue series, so the chart is a timeline again.
 *
 * **The report is sparse, by construction.** `services/reports._revenue` groups paid orders by
 * bucket, so a period with no takings produces no row and simply is not in the payload. That is the
 * right answer for a *table* of takings and the wrong one for a *chart* of them: three sales on the
 * 1st, the 15th and the 30th arrive as three consecutive rows, and three consecutive equal-width
 * bars say "three comparable periods, back to back" — a shape the data does not have. The gaps are
 * a large part of what a revenue chart is for.
 *
 * **The grid is derived from the payload, not recomputed from the rule.** Postgres puts week
 * buckets on Monday (ISO 8601), which `_revenue` calls deliberate and not configurable — and
 * writing "weeks start Monday" a second time in TypeScript is how the two of them eventually
 * disagree about where a week begins. So the *phase* of the grid is read off a bucket the server
 * already returned: step by whole grains from a real bucket start and every step lands on another
 * real bucket start, whatever rule produced the first one.
 *
 * A period that returned nothing at all fills to nothing: there is no bucket to take the phase
 * from, and a chart of an empty period is the empty state rather than a row of zeroes.
 *
 * Boundaries follow the server's own reading of the range (`_resolve_range`: inclusive calendar
 * dates). A leading bucket is kept when it **overlaps** the range rather than when it starts inside
 * it — the week containing a Wednesday `from` begins on the Monday before it, and that is the
 * bucket the server would have emitted for it.
 */
export function fillRevenueBuckets(
  buckets: readonly RevenueBucket[],
  range: Pick<ReportRange, "from_date" | "to_date" | "granularity">,
): RevenueBucket[] {
  if (buckets.length === 0) {
    return [];
  }
  const { granularity, from_date: from, to_date: to } = range;
  const known = new Map(buckets.map((bucket) => [bucket.start, bucket]));

  // Back from the earliest returned bucket while it still starts after the range does: if it does,
  // there is range in front of it that some earlier bucket covers. Stepping stops on the bucket
  // that *contains* `from`, which may legitimately start before it — the week containing a
  // Wednesday begins on the Monday before it, and that is the bucket the server would have emitted.
  let first = buckets[0].start;
  for (let guard = 0; first > from && guard < MAX_BUCKETS; guard += 1) {
    const previous = stepBucket(first, granularity, -1);
    if (previous === first) {
      break; // a start this cannot step is a start it cannot align; draw from it as it is
    }
    first = previous;
  }

  const filled: RevenueBucket[] = [];
  for (let start = first, guard = 0; start <= to && guard < MAX_BUCKETS; guard += 1) {
    filled.push(known.get(start) ?? { start, revenue: 0, orders: 0 });
    const next = stepBucket(start, granularity, 1);
    if (next === start) {
      break;
    }
    start = next;
  }

  // The grid is a derivation, and a derivation that lost a bucket would silently drop revenue off
  // the chart while the total above it still counted it. So the result is checked against what came
  // in: if any returned bucket did not land on the grid, the phase was wrong, and drawing exactly
  // what the server sent is better than drawing a prettier series that is missing a day's takings.
  const placed = new Set(filled.map((bucket) => bucket.start));
  const kept = buckets.every((bucket) => placed.has(bucket.start));
  return kept ? filled : [...buckets];
}

/** One revenue bucket plus its height in the chart, as a fraction of the tallest bucket. */
export type RevenueBar = RevenueBucket & {
  /** 0–1, against the largest bucket in this series. */
  ratio: number;
};

/**
 * Scale a revenue series against its own peak.
 *
 * Against the **peak rather than the total**, because the chart is a shape and not a pie: with 30
 * daily buckets, scaling to the total would make every bar about a thirtieth of the box high and
 * the series would read as flat no matter what happened in it.
 *
 * A period with no revenue at all — a genuine state of a real shop, and the one the seeded scratch
 * database is in — yields a zero ratio on every bucket rather than `NaN` from a divide by zero.
 * `NaN` in a CSS percentage silently produces a full-height bar, which is the wrong answer showing
 * confidently.
 */
export function revenueBars(buckets: readonly RevenueBucket[]): RevenueBar[] {
  const peak = buckets.reduce((highest, bucket) => Math.max(highest, bucket.revenue), 0);
  return buckets.map((bucket) => ({
    ...bucket,
    ratio: peak > 0 ? bucket.revenue / peak : 0,
  }));
}

/** One method-mix row plus its share of the mix. */
export type MethodShare = MethodMix & {
  /** 0–1, against the sum of the rows in this mix — see `methodShares`. */
  share: number;
};

/**
 * Each print method's share of the mix, **against the sum of the mix's own rows**.
 *
 * Deliberately not against `revenue.total`, and this is the one place the distinction bites. The
 * mix sums frozen `line_total`, which excludes shipping, and lines with no print method — every
 * catalogue and §9 upload order — are not in the mix at all (`schemas/reports.MethodMixOut`). So
 * the mix does not add up to the revenue tile beside it, by design. Sharing against that tile would
 * render two slices that never reach 100% between them, which reads as a bug in the report rather
 * than as the deliberate difference it is.
 *
 * An empty or all-zero mix shares out as zero rather than `NaN`, for the same reason as above.
 */
export function methodShares(rows: readonly MethodMix[]): MethodShare[] {
  const total = rows.reduce((sum, row) => sum + row.revenue, 0);
  return rows.map((row) => ({
    ...row,
    share: total > 0 ? row.revenue / total : 0,
  }));
}

/**
 * Move a `YYYY-MM-DD` calendar date by whole days, staying a calendar date.
 *
 * The period presets need a start date for "the last N days ending on the day the shop is having",
 * and that day comes off the server's own resolved range — today in `reports.timezone`, which is
 * not necessarily today in the browser's. Doing the arithmetic in UTC keeps it that way: nothing
 * here reads the local clock, so a staff member travelling does not shift the shop's calendar.
 *
 * A malformed input is returned unchanged, matching `formatDate`'s forgiving reader: a report
 * should show the value it was given rather than an invented one.
 */
export function shiftDate(value: string, days: number): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) {
    return value;
  }
  const at = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  at.setUTCDate(at.getUTCDate() + days);
  return at.toISOString().slice(0, 10);
}
