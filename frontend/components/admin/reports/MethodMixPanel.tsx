"use client";

import { useLocale, useTranslations } from "next-intl";

import { methodShares } from "../../../lib/admin/reports";
import type { MethodMix } from "../../../lib/api/reports";
import { formatMoney, formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import type { Locale } from "../../../i18n/routing";

// §11's *"method mix"* — how the period's pressed work divided between sublimation and vinyl.
//
// **The method names come from the configurator's own bag**, the same one `AdminOrderQueue` reads
// (Rule 4): one name for a press method across the whole product, rather than a second admin-only
// translation to drift from it. An unknown value degrades to the raw machine string instead of
// vanishing — a method the shop has that the message files do not know about is a fact worth
// showing.
//
// **The shares are of the mix, not of the revenue above.** `methodShares` says why at length: the
// mix sums `line_total`, which excludes shipping, and unpressed lines are not in it at all. The
// note under the heading tells the shop the same thing, because two shares that add to 100% beside
// a larger revenue figure otherwise reads as a missing slice.

export function MethodMixPanel({ rows }: { rows: readonly MethodMix[] }) {
  const t = useTranslations("AdminReports");
  const tMethod = useTranslations("Configurator.method");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minor: number) => formatMoney(minor, { locale, numeralSystem });
  const number = (value: number) => formatNumber(value, { locale, numeralSystem });

  const methodLabel = (value: string) => (tMethod.has(value) ? tMethod(value) : value);
  const shares = methodShares(rows);

  return (
    <section className="mb-10">
      <h2 className="mb-1 text-lg font-semibold">{t("methodMixTitle")}</h2>
      <p className="mb-3 max-w-prose text-sm text-neutral-600">{t("methodMixNote")}</p>

      {shares.length === 0 ? (
        <p className="text-sm">{t("methodMixEmpty")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("methodLabel")}</th>
                <th className="py-2 text-start">{t("revenueLabel")}</th>
                <th className="py-2 text-start">{t("unitsLabel")}</th>
                <th className="py-2 text-start">{t("shareLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {shares.map((row) => (
                <tr key={row.method} className="border-b">
                  <td className="py-2">{methodLabel(row.method)}</td>
                  <td className="py-2">{money(row.revenue)}</td>
                  <td className="py-2">{number(row.units)}</td>
                  <td className="py-2">
                    <span className="flex items-center gap-2">
                      {/* The bar grows from the reading edge, so it fills rightwards on `/en` and
                          leftwards on `/ar` — a physical `left` here would grow the wrong way in
                          the default locale (Rule 5). */}
                      <span
                        aria-hidden
                        className="block h-2 min-w-24 flex-1 overflow-hidden rounded bg-neutral-200"
                      >
                        <span
                          className="block h-full bg-neutral-800"
                          style={{ inlineSize: `${row.share * 100}%` }}
                        />
                      </span>
                      <span className="whitespace-nowrap text-sm">
                        {t("sharePercent", {
                          // One decimal: a mix of two methods is read as "62.5% vinyl", and
                          // rounding that to 63 loses the half a press day it stands for.
                          share: formatNumber(row.share * 100, {
                            locale,
                            numeralSystem,
                            maximumFractionDigits: 1,
                          }),
                        })}
                      </span>
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
