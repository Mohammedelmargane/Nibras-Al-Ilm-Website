"use client";

import { useLocale, useTranslations } from "next-intl";

import { fillRevenueBuckets, revenueBars } from "../../../lib/admin/reports";
import type { ReportRange, RevenueBucket } from "../../../lib/api/reports";
import { formatDate, formatMoney, numeralSystemForLocale } from "../../../lib/format/numerals";
import type { Locale } from "../../../i18n/routing";

// §11's *"revenue by period"* — the series, drawn.
//
// **No charting library, and the stack is the reason** (CLAUDE.md pins it; SPEC §1 names no such
// dependency). A revenue series is a row of boxes with a height, which CSS already does — and the
// RTL behaviour comes out right for free rather than being fought for. The bars sit in a logical
// flex row, so time runs start→end: left→right on `/en`, **right→left on `/ar`**, which is the
// direction an Arabic reader's eye travels. A library whose axis is expressed in `left` would have
// to be argued with here (Rule 5).
//
// **Nothing is computed on a figure.** `revenueBars` returns a ratio against the tallest bucket,
// and the ratio drives a CSS percentage only; every number rendered is the server's integer
// through `formatMoney` (Rule 2, §12).
//
// **The series is readable without being seen.** Each bar is a list item carrying the whole fact —
// its date, its revenue and its order count — as an accessible label, because a bar with a title
// attribute and nothing else is a chart that only exists for a mouse.
//
// **The empty periods are put back before anything is drawn.** The report is sparse — a day with no
// takings produces no row — and three sales on the 1st, the 15th and the 30th would otherwise draw
// as three bars side by side, which says "three comparable periods, back to back" about data that
// says nothing of the kind. `fillRevenueBuckets` restores the gaps without inventing a figure: the
// bars it adds are zero.

export function RevenueChart({
  buckets,
  range,
}: {
  buckets: readonly RevenueBucket[];
  range: Pick<ReportRange, "from_date" | "to_date" | "granularity">;
}) {
  const t = useTranslations("AdminReports");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minor: number) => formatMoney(minor, { locale, numeralSystem });
  const day = (iso: string) => formatDate(iso, { locale, numeralSystem });

  const bars = revenueBars(fillRevenueBuckets(buckets, range));
  const hasRevenue = bars.some((bar) => bar.revenue > 0);

  return (
    <section className="mb-10">
      <h2 className="mb-1 text-lg font-semibold">{t("revenueTitle")}</h2>
      <p className="mb-3 max-w-prose text-sm text-neutral-600">{t("revenueNote")}</p>

      {bars.length === 0 || !hasRevenue ? (
        <p className="text-sm">{t("revenueEmpty")}</p>
      ) : (
        // Scrolls inside its own box so a 366-day series never takes the page sideways with it
        // (§14, the pattern `InventoryTable` established).
        <div className="overflow-x-auto pb-2">
          <ul className="flex h-48 items-end gap-1">
            {bars.map((bar) => {
              // One string for both readers rather than two that can drift: `aria-label` carries it
              // to a screen reader and `title` to a pointer. Thirty bars cannot each wear a visible
              // date without becoming unreadable, so the axis below names the two ends and the
              // hover names any one of them.
              const label = t("bucketLabel", {
                date: day(bar.start),
                revenue: money(bar.revenue),
                orders: bar.orders,
              });
              return (
                <li
                  key={bar.start}
                  className="flex h-full min-w-6 flex-1 flex-col justify-end"
                  aria-label={label}
                  title={label}
                >
                  {/* A bucket with real revenue never renders as nothing: a floor of 2% keeps a
                      quiet day visible as a quiet day rather than as a gap in the series. */}
                  <span
                    className="block rounded-t bg-neutral-800"
                    style={{ height: `${Math.max(bar.ratio * 100, bar.revenue > 0 ? 2 : 0)}%` }}
                  />
                </li>
              );
            })}
          </ul>

          {/* Both ends of the axis, so a wall of undated bars has an orientation. `aria-hidden`
              because each bar already says its own date — read out, this row would be two dates
              with nothing to attach them to. Logical order puts the first bucket at the reading
              edge, which is the right under `dir="rtl"`, matching the bars above it. */}
          <p aria-hidden className="mt-1 flex justify-between text-xs text-neutral-500">
            <span>{day(bars[0].start)}</span>
            <span>{day(bars[bars.length - 1].start)}</span>
          </p>
        </div>
      )}
    </section>
  );
}
