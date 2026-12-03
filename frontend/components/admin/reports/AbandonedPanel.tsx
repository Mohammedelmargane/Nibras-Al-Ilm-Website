"use client";

import { useLocale, useTranslations } from "next-intl";

import type { Abandoned } from "../../../lib/api/reports";
import { formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import type { Locale } from "../../../i18n/routing";

// §11's *"abandoned configurator sessions"* (Q8/D27) — and, more usefully than the count, what the
// customer was trying to make when they gave up.
//
// **What the count is, and why the definition is on the screen.** An abandoned design reached no
// cart, no order and **no class list**, and has sat untouched past `reports.abandoned_after_days`.
// That third exclusion is not a detail: `materialise_units` writes one real design row per
// graduate, none of them referenced by a cart or an order, so a definition missing it reports a
// successful sixty-name class order as sixty abandoned sessions. The threshold travels in the
// payload so the note can state what "abandoned" currently means without a second round trip, and
// so a shop that changes the Setting sees the sentence change with it (Rule 4).
//
// The two breakdowns are read live off the current catalogue: an abandoned design was never sold,
// so there is no frozen snapshot to be faithful to.

export function AbandonedPanel({ abandoned }: { abandoned: Abandoned }) {
  const t = useTranslations("AdminReports");
  const tMethod = useTranslations("Configurator.method");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const number = (value: number) => formatNumber(value, { locale, numeralSystem });

  const methodLabel = (value: string) => (tMethod.has(value) ? tMethod(value) : value);

  return (
    <section className="mb-10">
      <h2 className="mb-1 text-lg font-semibold">{t("abandonedTitle")}</h2>
      <p className="mb-1 text-sm">{t("abandonedBody", { count: abandoned.count })}</p>
      <p className="mb-3 max-w-prose text-sm text-neutral-600">
        {t("abandonedNote", { days: abandoned.threshold_days })}
      </p>

      {abandoned.count > 0 && (
        <div className="flex flex-wrap gap-x-10 gap-y-6">
          {abandoned.by_stole.length > 0 && (
            <div className="min-w-64">
              <h3 className="mb-2 text-sm font-semibold">{t("abandonedByStole")}</h3>
              <table className="w-full text-start">
                <thead>
                  <tr className="border-b">
                    <th className="py-1 text-start">{t("productLabel")}</th>
                    <th className="py-1 text-start">{t("countLabel")}</th>
                  </tr>
                </thead>
                <tbody>
                  {abandoned.by_stole.map((row) => (
                    <tr key={row.stole_base_id} className="border-b">
                      <td className="py-1">
                        {locale === "ar"
                          ? `${row.style_name_ar} ${row.name_ar}`
                          : `${row.style_name_en} ${row.name_en}`}
                      </td>
                      <td className="py-1">{number(row.count)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {abandoned.by_method.length > 0 && (
            <div className="min-w-48">
              <h3 className="mb-2 text-sm font-semibold">{t("abandonedByMethod")}</h3>
              <table className="w-full text-start">
                <thead>
                  <tr className="border-b">
                    <th className="py-1 text-start">{t("methodLabel")}</th>
                    <th className="py-1 text-start">{t("countLabel")}</th>
                  </tr>
                </thead>
                <tbody>
                  {abandoned.by_method.map((row) => (
                    <tr key={row.method} className="border-b">
                      <td className="py-1">{methodLabel(row.method)}</td>
                      <td className="py-1">{number(row.count)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
