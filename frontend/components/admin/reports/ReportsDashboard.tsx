"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { adminReportsQuery } from "../../../lib/api/queries";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import {
  formatDate,
  formatMoney,
  formatNumber,
  numeralSystemForLocale,
} from "../../../lib/format/numerals";
import type { Locale } from "../../../i18n/routing";
import { AbandonedPanel } from "./AbandonedPanel";
import { MethodMixPanel } from "./MethodMixPanel";
import { PeriodSelector, type PeriodSelection } from "./PeriodSelector";
import { RevenueChart } from "./RevenueChart";
import { TopProductsTable } from "./TopProductsTable";

// §11's *"Reports: revenue by period, top products, method mix, average order value, abandoned
// configurator sessions"* — the screen (phase-7 T18).
//
// T17 built all five figures and nothing called them: the API was the only way in, which meant §11's
// reports were readable by a developer with an HTTP client and not by the shop. This is the way in.
//
// **One request, not five.** The backend answers the whole dashboard over one window for a reason
// worth restating here: five round trips would let the five halves of one screen describe five
// slightly different periods, and the discrepancy would show up as a report that quietly disagrees
// with itself.
//
// **Nothing is computed on a figure** (Rule 2). Money is divided by the currency scale for display
// and that is the only arithmetic that touches it; the average order value is the server's, already
// rounded once (§4), never `total / order_count` recomputed here. The chart's bar heights and the
// mix's share widths are drawing, not figures — they live in `lib/admin/reports` with tests.
//
// **D2 is a property of this file too.** No component under `reports/` renders a customer name,
// phone, email, address or order number, because the payload carries none: a report answers what
// sold, not who bought it.

export function ReportsDashboard() {
  const t = useTranslations("AdminReports");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("AdminReports.errors");

  // Starts empty on purpose: with no bounds the server fills the window from
  // `reports.default_period_days`, so the first thing the shop sees is the period *it* configured
  // rather than one this component picked (Rule 4).
  const [selection, setSelection] = useState<PeriodSelection>({ granularity: "day" });
  // Today in the reporting timezone, captured from the first resolved range — see `PeriodSelector`
  // on why the browser's clock is not consulted. Held across selections so a preset pressed after
  // a custom range still counts back from the shop's today rather than from the range's end.
  const [anchor, setAnchor] = useState<string | null>(null);

  const { data, isPending, error } = useQuery(adminReportsQuery(selection));

  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minor: number) => formatMoney(minor, { locale, numeralSystem });
  const number = (value: number) => formatNumber(value, { locale, numeralSystem });
  const day = (iso: string) => formatDate(iso, { locale, numeralSystem });

  if (isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }

  // A range the server refuses leaves `data` undefined, and the selector has to survive it: both
  // refusals are about the window the caller typed, so a screen that replaced itself with an error
  // box would strand the staff member with no control to fix it and no anchor to reset from. The
  // selector renders without presets (they arrive with a successful payload), and "back to the
  // default period" clears both bounds — a window that cannot be refused.
  if (!data) {
    return (
      <main className="p-6">
        <h1 className="mb-4 text-2xl font-bold">{t("title")}</h1>
        <PeriodSelector
          presets={[]}
          anchor={anchor ?? ""}
          selection={selection}
          onChange={setSelection}
          onReset={() => setSelection({ granularity: selection.granularity })}
        />
        <p role="alert" className="text-red-600">
          {errorMessage(error)}
        </p>
      </main>
    );
  }

  const today = anchor ?? data.range.to_date;

  return (
    <main className="p-6">
      <h1 className="mb-2 text-2xl font-bold">{t("title")}</h1>
      <p className="mb-6 max-w-prose text-sm text-neutral-600">{t("intro")}</p>

      <PeriodSelector
        presets={data.period_presets}
        anchor={today}
        selection={selection}
        onChange={(next) => {
          setAnchor(today);
          setSelection(next);
        }}
        onReset={() => setSelection({ granularity: selection.granularity })}
      />

      {/* The window actually reported on, and the zone its days were counted in. Echoed rather
          than restated from the selection, because the server fills in whichever bound the caller
          left out — and because a boundary the screen states is one a shop can audit (D30). */}
      <p className="mb-6 text-sm text-neutral-600">
        <span className="font-medium">
          {t("rangeSummary", { from: day(data.range.from_date), to: day(data.range.to_date) })}
        </span>{" "}
        <span>{t("timezoneNote", { timezone: data.range.timezone })}</span>
      </p>

      <div className="mb-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Tile label={t("revenueTotal")} value={money(data.revenue.total)} />
        <Tile label={t("orderCount")} value={number(data.revenue.order_count)} />
        <Tile label={t("averageOrderValue")} value={money(data.revenue.average_order_value)} />
        <Tile label={t("abandonedTile")} value={number(data.abandoned.count)} />
      </div>

      <RevenueChart buckets={data.revenue.buckets} range={data.range} />
      <TopProductsTable rows={data.top_products} />
      <MethodMixPanel rows={data.method_mix} />
      <AbandonedPanel abandoned={data.abandoned} />
    </main>
  );
}

// §11's *"average order value"* and its three neighbours. Four server integers, formatted and not
// touched otherwise.
function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded border p-4">
      <p className="text-sm text-neutral-600">{label}</p>
      <p className="mt-1 text-2xl font-bold">{value}</p>
    </div>
  );
}
