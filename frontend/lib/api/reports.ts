import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { currencySchema } from "./cart";

// Zod mirror of the §11 reporting contract (`backend/app/schemas/reports.py`, phase-7 T17).
//
// **Read-only, and there is nothing here to write.** A report is a view of orders and designs that
// already exist; every number in this payload was frozen by the checkout that produced it. There is
// no create/update shape in this file and there should never be one.
//
// **Every money field is an integer minor unit (dirham), and the screen only ever divides it for
// display** (Rule 2). Nothing on the client recomputes a price, a total or an average — the whole
// point of the backend summing frozen columns is lost the moment a component does arithmetic of its
// own on the result.
//
// **Bilingual passthrough**, like every other admin contract: both `*_ar` and `*_en` travel and the
// screen picks one, because the staff member reads in whichever locale they are in.
//
// **No identity field exists in this mirror, and that is a rule rather than an omission**
// (`docs/decisions/phase-7-decisions.md` D2): a report answers *what sold*, not *who bought it*.
// The backend asserts it against the serialised body in `test_reports`; there is nothing here to
// render even if a component wanted to.

// How the revenue series is bucketed. **Structural, not shop data** — three calendar grains, named
// as a `Literal` in the Pydantic schema for exactly that reason — so mirroring it as a TypeScript
// tuple is not the Rule 4 drift that `period_presets` exists to avoid. The presets *are* shop data
// and are read off the payload; these three are the API's own vocabulary.
export const REPORT_GRANULARITIES = ["day", "week", "month"] as const;
export const reportGranularitySchema = z.enum(REPORT_GRANULARITIES);

// A catalogue product (standard or §9 upload) or a configured stole pair. The two are ranked in one
// list because the shop sells both.
export const topSellerKindSchema = z.enum(["product", "stole"]);

// The window actually reported on. `timezone` is the resolved name, not the raw `Setting` row: the
// dates are **calendar dates in that zone** (D30), so echoing it is what lets the screen state its
// own boundary instead of implying UTC.
export const reportRangeSchema = z.object({
  from_date: z.string(),
  to_date: z.string(),
  granularity: reportGranularitySchema,
  timezone: z.string(),
});

export const revenueBucketSchema = z.object({
  start: z.string(),
  revenue: z.number().int(),
  orders: z.number().int(),
});

export const revenueSchema = z.object({
  buckets: z.array(revenueBucketSchema),
  total: z.number().int(),
  order_count: z.number().int(),
  // Rounded once, server-side (§4). Never `total / order_count` on the client — that is a second
  // rounding of a number the server already rounded, and it disagrees with itself at the edges.
  average_order_value: z.number().int(),
});

// One ranked row, carrying **both** measures. `style_name_*` is null when the pair has since been
// removed: the label degrades, the figures do not.
export const topSellerSchema = z.object({
  kind: topSellerKindSchema,
  id: z.number().int(),
  name_ar: z.string(),
  name_en: z.string(),
  style_name_ar: z.string().nullable(),
  style_name_en: z.string().nullable(),
  revenue: z.number().int(),
  units: z.number().int(),
});

// `method` is the frozen `PrintMethod` value off the line's own snapshot — the same expression the
// §11 order queue filters on. Rendered through the shared `Configurator.method` bag, never as a
// name written into TypeScript (Rule 4).
export const methodMixSchema = z.object({
  method: z.string(),
  revenue: z.number().int(),
  units: z.number().int(),
});

export const abandonedStoleSchema = z.object({
  stole_base_id: z.number().int(),
  name_ar: z.string(),
  name_en: z.string(),
  style_name_ar: z.string(),
  style_name_en: z.string(),
  count: z.number().int(),
});

export const abandonedMethodSchema = z.object({
  method: z.string(),
  count: z.number().int(),
});

// `threshold_days` rides along so the screen can say what "abandoned" currently means without a
// second round trip — the same reason the inventory payload carries its own low-stock levels.
export const abandonedSchema = z.object({
  count: z.number().int(),
  threshold_days: z.number().int(),
  by_stole: z.array(abandonedStoleSchema),
  by_method: z.array(abandonedMethodSchema),
});

// The whole dashboard in one response, following `admin_inventory`'s precedent: five round trips
// would let the five halves of one screen describe five slightly different windows.
export const reportsSchema = z.object({
  range: reportRangeSchema,
  period_presets: z.array(z.number().int()),
  currency: currencySchema,
  revenue: revenueSchema,
  top_products: z.array(topSellerSchema),
  method_mix: z.array(methodMixSchema),
  abandoned: abandonedSchema,
});

export type ReportGranularity = z.infer<typeof reportGranularitySchema>;
export type ReportRange = z.infer<typeof reportRangeSchema>;
export type RevenueBucket = z.infer<typeof revenueBucketSchema>;
export type Revenue = z.infer<typeof revenueSchema>;
export type TopSeller = z.infer<typeof topSellerSchema>;
export type MethodMix = z.infer<typeof methodMixSchema>;
export type AbandonedStole = z.infer<typeof abandonedStoleSchema>;
export type AbandonedMethod = z.infer<typeof abandonedMethodSchema>;
export type Abandoned = z.infer<typeof abandonedSchema>;
export type Reports = z.infer<typeof reportsSchema>;

/**
 * The window to report on. Omit both dates for the server's default period.
 *
 * `from` / `to` are inclusive calendar dates (`YYYY-MM-DD`) **in the reporting timezone**, not
 * instants — so "1 to 9 September" is nine whole days. The client never converts them, and never
 * computes one from its own clock: the browser's zone is not the shop's.
 */
export type ReportParams = {
  from?: string;
  to?: string;
  granularity: ReportGranularity;
};

export function getReports({ from, to, granularity }: ReportParams): Promise<Reports> {
  return apiFetch(`/admin/reports${queryString({ from, to, granularity })}`, reportsSchema);
}
