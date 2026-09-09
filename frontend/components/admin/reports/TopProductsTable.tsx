"use client";

import { useLocale, useTranslations } from "next-intl";

import type { TopSeller } from "../../../lib/api/reports";
import { formatMoney, formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import type { Locale } from "../../../i18n/routing";

// §11's *"top products"*, ranked as the server ranked it.
//
// **Ranked by revenue, with units as a column — not a toggle** (product owner, 2026-09-09). The
// backend ranks by revenue and truncates to `reports.top_products_limit`, so re-sorting the ten
// rows in hand by units would produce "the top ten by revenue, reordered" under a units heading:
// a different list, whose omissions are exactly the rows a units ranking exists to surface. A
// cheap high-volume product that missed the revenue cut would still be missing, and nothing on the
// screen would say so. The note under the heading states this rather than leaving it to be
// discovered.
//
// Catalogue products and configured stoles rank in **one** list because the shop sells both, and a
// "top products" table showing only the catalogue would omit the core business. `kind` says which,
// from the message bag.
//
// **The names are the server's, and which one is live is its decision, not this component's.**
// Grouping is on the frozen id; the label beside it is read from the current catalogue with the
// frozen snapshot as fallback (D29), so a product renamed mid-period is one row rather than two.
// Nothing here reconstructs a name.

export function TopProductsTable({ rows }: { rows: readonly TopSeller[] }) {
  const t = useTranslations("AdminReports");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minor: number) => formatMoney(minor, { locale, numeralSystem });
  const number = (value: number) => formatNumber(value, { locale, numeralSystem });

  // A pair is a colour cut in a style, so naming one needs both halves — and `style_name_*` is null
  // when the pair has since been removed, in which case the colour alone is what is left to say.
  const name = (row: TopSeller) => {
    const base = locale === "ar" ? row.name_ar : row.name_en;
    const style = locale === "ar" ? row.style_name_ar : row.style_name_en;
    return style ? `${style} ${base}` : base;
  };

  return (
    <section className="mb-10">
      <h2 className="mb-1 text-lg font-semibold">{t("topProductsTitle")}</h2>
      <p className="mb-3 max-w-prose text-sm text-neutral-600">{t("topProductsNote")}</p>

      {rows.length === 0 ? (
        <p className="text-sm">{t("topProductsEmpty")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("rankLabel")}</th>
                <th className="py-2 text-start">{t("productLabel")}</th>
                <th className="py-2 text-start">{t("kindLabel")}</th>
                <th className="py-2 text-start">{t("revenueLabel")}</th>
                <th className="py-2 text-start">{t("unitsLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                // The two kinds are independent id sequences, so the key needs both.
                <tr key={`${row.kind}-${row.id}`} className="border-b">
                  <td className="py-2">{number(index + 1)}</td>
                  <td className="py-2">{name(row)}</td>
                  <td className="py-2">{t(`kind.${row.kind}`)}</td>
                  <td className="py-2">{money(row.revenue)}</td>
                  <td className="py-2">{number(row.units)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
