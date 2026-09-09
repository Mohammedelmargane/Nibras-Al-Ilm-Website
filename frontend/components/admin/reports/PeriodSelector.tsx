"use client";

import { useTranslations } from "next-intl";

import { REPORT_GRANULARITIES, type ReportGranularity } from "../../../lib/api/reports";
import { shiftDate } from "../../../lib/admin/reports";

// The window the §11 dashboard reports on.
//
// **The presets are the shop's, not the screen's** (Rule 4). `reports.period_presets` is a Setting
// row and travels in the response, so a shop that reports by fortnight adds `14` to a row rather
// than waiting for a release — the same reason the §9 accepted-type list is not a TypeScript array.
// The three grains beside them *are* the screen's, because they are the API's own vocabulary: the
// schema names them a `Literal` and calls them "structural — three calendar grains, not shop data".
//
// **"Today" comes off the server, and this is the whole reason `anchor` exists.** A preset means
// "the last N days ending today", and today in `reports.timezone` (D30) is not necessarily today in
// the browser's zone — at 01:00 in Tripoli a browser in London is still on yesterday. So the anchor
// is the `to_date` of the range the server resolved, and every preset counts back from that. The
// browser's clock is never read here.
//
// Logical properties throughout (Rule 5): under `dir="rtl"` the presets run right-to-left and
// "from" sits to the right of "to", which is the order an Arabic reader meets them in.

export type PeriodSelection = {
  from?: string;
  to?: string;
  granularity: ReportGranularity;
};

export function PeriodSelector({
  presets,
  anchor,
  selection,
  onChange,
  onReset,
}: {
  /** `period_presets` from the payload — day counts, in the shop's own order. */
  presets: readonly number[];
  /** Today in the reporting timezone: the `to_date` the server resolved for the default window. */
  anchor: string;
  selection: PeriodSelection;
  onChange: (next: PeriodSelection) => void;
  onReset: () => void;
}) {
  const t = useTranslations("AdminReports");

  // Inclusive bounds: "the last 7 days ending the 10th" is the 4th to the 10th, which is how the
  // backend reads them too (`_resolve_range`: "nine September days, the last of them whole").
  const selectPreset = (days: number) =>
    onChange({ ...selection, from: shiftDate(anchor, -(days - 1)), to: anchor });

  return (
    <fieldset className="mb-6 rounded border p-4">
      <legend className="px-2 text-sm font-medium">{t("periodLegend")}</legend>

      <div className="flex flex-wrap items-end gap-x-4 gap-y-3">
        <div className="flex flex-wrap gap-2">
          {presets.map((days) => {
            const isSelected =
              selection.to === anchor && selection.from === shiftDate(anchor, -(days - 1));
            return (
              <button
                key={days}
                type="button"
                aria-pressed={isSelected}
                onClick={() => selectPreset(days)}
                className={`rounded border px-3 py-2 text-sm ${
                  isSelected ? "border-neutral-900 bg-neutral-900 text-white" : ""
                }`}
              >
                {t("presetDays", { days })}
              </button>
            );
          })}
        </div>

        <label className="space-y-1">
          <span className="block text-sm font-medium">{t("fromLabel")}</span>
          <input
            type="date"
            value={selection.from ?? ""}
            onChange={(event) => onChange({ ...selection, from: event.target.value || undefined })}
            className="rounded border px-3 py-2"
          />
        </label>

        <label className="space-y-1">
          <span className="block text-sm font-medium">{t("toLabel")}</span>
          <input
            type="date"
            value={selection.to ?? ""}
            onChange={(event) => onChange({ ...selection, to: event.target.value || undefined })}
            className="rounded border px-3 py-2"
          />
        </label>

        <label className="space-y-1">
          <span className="block text-sm font-medium">{t("granularityLabel")}</span>
          <select
            value={selection.granularity}
            onChange={(event) =>
              onChange({ ...selection, granularity: event.target.value as ReportGranularity })
            }
            className="rounded border px-3 py-2"
          >
            {REPORT_GRANULARITIES.map((value) => (
              <option key={value} value={value}>
                {t(`granularity.${value}`)}
              </option>
            ))}
          </select>
        </label>

        {/* The way back from a window the server refuses. Both refusals are about the range the
            caller asked for, so the recovery is a range that cannot be refused: clearing both
            bounds hands the decision back to `reports.default_period_days`. Without this a staff
            member who typed one bad date would have to reload the page to escape it. */}
        <button type="button" onClick={onReset} className="rounded border px-3 py-2 text-sm">
          {t("reset")}
        </button>
      </div>
    </fieldset>
  );
}
