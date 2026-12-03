"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { adminInventoryQuery } from "../../lib/api/queries";
import { millimetresToMetres } from "../../lib/format/length";
import { formatNumber, numeralSystemForLocale } from "../../lib/format/numerals";
import { Link } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";

// §11's *"Inventory: stole stock, vinyl roll remaining length with low-stock alerts"* — the screen.
// Movement has been automatic since Phase 4, but stock was only ever visible inside the edit forms
// that happen to carry it, and a stole's count was not visible anywhere at all.
//
// **Read-only, and it links out rather than editing.** Restocking is editing the row that holds the
// number, which the configurator screens already do; a second control onto the same column is how
// the two of them drift. This screen answers "what is left, and what is low", and hands the shop to
// the form that changes it.
//
// The band is the **server's** (`is_low`, computed against the `Setting` thresholds the alert
// itself fired against), never recomputed here — a screen that decides "low" for itself is a screen
// that can contradict the message the shop just received on WhatsApp. Only the *unit* is converted
// here: millimetres are what the column stores, metres are what the shop measures in.

export function InventoryTable() {
  const t = useTranslations("AdminInventory");
  const locale = useLocale() as Locale;
  const { data, isPending, isError } = useQuery(adminInventoryQuery());

  const numeralSystem = numeralSystemForLocale(locale);
  const number = (value: number) => formatNumber(value, { locale, numeralSystem });
  const metres = (mm: number) => t("metres", { metres: number(millimetresToMetres(mm)) });

  if (isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }
  if (isError) {
    return <p className="p-6 text-red-600">{t("errors.generic")}</p>;
  }

  return (
    <main className="p-6">
      <h1 className="mb-2 text-2xl font-bold">{t("title")}</h1>
      <p className="mb-6 max-w-prose text-sm text-neutral-600">{t("intro")}</p>

      <section className="mb-10">
        <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 className="text-lg font-semibold">{t("stolesTitle")}</h2>
          <p className="text-sm text-neutral-600">
            {t("stoleThreshold", { count: number(data.stole_low_stock_qty) })}
          </p>
        </div>
        {data.stoles.length === 0 ? (
          <p>{t("stolesEmpty")}</p>
        ) : (
          // The table scrolls inside its own box so the page never scrolls sideways and carries
          // the controls off-screen with it (§14, the pattern the vinyl screen established).
          <div className="overflow-x-auto">
            <table className="w-full text-start">
              <thead>
                <tr className="border-b">
                  <th className="py-2 text-start">{t("colourLabel")}</th>
                  <th className="py-2 text-start">{t("styleLabel")}</th>
                  <th className="py-2 text-start">{t("remainingLabel")}</th>
                  <th className="py-2 text-start">{t("statusLabel")}</th>
                  <th className="py-2 text-start">{t("actionsLabel")}</th>
                </tr>
              </thead>
              <tbody>
                {data.stoles.map((row) => (
                  <tr key={row.id} className="border-b">
                    <td className="py-2">
                      <span className="flex items-center gap-2">
                        <span
                          aria-hidden
                          className="inline-block h-6 w-6 rounded-full border"
                          style={{ backgroundColor: row.hex }}
                        />
                        {locale === "ar" ? row.name_ar : row.name_en}
                      </span>
                    </td>
                    <td className="py-2">
                      {locale === "ar" ? row.style_name_ar : row.style_name_en}
                    </td>
                    <td className="py-2">{t("units", { count: number(row.stock_qty) })}</td>
                    <td className="py-2">
                      <StockBadge quantity={row.stock_qty} isLow={row.is_low} />
                    </td>
                    <td className="py-2">
                      <Link href="/admin/configurator/stoles" className="underline">
                        {t("restock")}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section>
        <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 className="text-lg font-semibold">{t("vinylTitle")}</h2>
          <p className="text-sm text-neutral-600">
            {t("vinylThreshold", {
              metres: number(millimetresToMetres(data.vinyl_low_stock_mm)),
            })}
          </p>
        </div>
        {data.vinyl.length === 0 ? (
          <p>{t("vinylEmpty")}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-start">
              <thead>
                <tr className="border-b">
                  <th className="py-2 text-start">{t("colourLabel")}</th>
                  <th className="py-2 text-start">{t("remainingLabel")}</th>
                  <th className="py-2 text-start">{t("statusLabel")}</th>
                  <th className="py-2 text-start">{t("actionsLabel")}</th>
                </tr>
              </thead>
              <tbody>
                {data.vinyl.map((row) => (
                  <tr key={row.id} className="border-b">
                    <td className="py-2">
                      <span className="flex items-center gap-2">
                        <span
                          aria-hidden
                          className="inline-block h-6 w-6 rounded-full border"
                          style={{ backgroundColor: row.hex }}
                        />
                        {locale === "ar" ? row.name_ar : row.name_en}
                      </span>
                    </td>
                    <td className="py-2">{metres(row.stock_length_mm)}</td>
                    <td className="py-2">
                      <StockBadge quantity={row.stock_length_mm} isLow={row.is_low} />
                    </td>
                    <td className="py-2">
                      <Link href="/admin/configurator/vinyl" className="underline">
                        {t("restock")}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}

// Three states, not two: empty is worth separating from low, because a roll at zero has already
// stopped a job while a low one has only warned about it. `quantity` is whatever the row's own unit
// counts — a stole or a millimetre — since "is there any left" reads the same in both.
function StockBadge({ quantity, isLow }: { quantity: number; isLow: boolean }) {
  const t = useTranslations("AdminInventory");
  if (quantity <= 0) {
    return (
      <span className="rounded bg-red-100 px-2 py-1 text-xs text-red-800">{t("outOfStock")}</span>
    );
  }
  if (isLow) {
    return (
      <span className="rounded bg-amber-100 px-2 py-1 text-xs text-amber-900">{t("low")}</span>
    );
  }
  return <span className="text-xs text-neutral-600">{t("ok")}</span>;
}
