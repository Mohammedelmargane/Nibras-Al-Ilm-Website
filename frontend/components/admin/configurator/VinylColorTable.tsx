"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { deactivateVinylColor, type AdminVinylColor } from "../../../lib/api/admin-configurator";
import { adminVinylColorsQuery } from "../../../lib/api/queries";
import { millimetresToMetres } from "../../../lib/format/length";
import { formatMoney, formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import { VinylColorForm } from "./VinylColorForm";
import type { Locale } from "../../../i18n/routing";

// The §11 vinyl inventory: every `VinylColor` row, **including retired ones** (the storefront
// palette shows only active ones, so this is the only place a retired colour is visible to bring
// back). Restocking is the routine weekly act this screen exists for — a roll that has run down is
// still a row, and the editor greys its swatch until the length here goes back up.
//
// Money and lengths are display-only here (Rule 2): the shared formatter renders them in the
// locale's own numerals, and the roll's stored millimetres are shown as the metres the shop
// measures in.

export function VinylColorTable() {
  const t = useTranslations("AdminConfigurator");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const { data, isPending, isError } = useQuery(adminVinylColorsQuery());

  // `null` = nothing open; `"new"` = the create form; a row = editing that row.
  const [editing, setEditing] = useState<AdminVinylColor | "new" | null>(null);

  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minorUnits: number) => formatMoney(minorUnits, { locale, numeralSystem });
  const metres = (mm: number) =>
    t("metres", { metres: formatNumber(millimetresToMetres(mm), { locale, numeralSystem }) });

  const retire = useMutation({
    mutationFn: (id: number) => deactivateVinylColor(id, csrfToken ?? ""),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin-vinyl-colors"] }),
  });

  if (isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }
  if (isError) {
    return <p className="p-6 text-red-600">{t("errors.generic")}</p>;
  }

  return (
    <main className="p-6">
      <div className="mb-4 flex items-center justify-between">
        <h1 className="text-2xl font-bold">{t("vinylTitle")}</h1>
        <button
          type="button"
          onClick={() => setEditing("new")}
          className="rounded bg-black px-3 py-2 text-white"
        >
          {t("newVinyl")}
        </button>
      </div>
      <p className="mb-4 max-w-prose text-sm text-neutral-600">{t("vinylIntro")}</p>

      {editing !== null && (
        <div className="mb-6">
          <VinylColorForm
            key={editing === "new" ? "new" : editing.id}
            color={editing === "new" ? undefined : editing}
            onDone={() => setEditing(null)}
          />
        </div>
      )}

      {retire.isError && (
        <p className="mb-4 text-sm text-red-600" role="alert">
          {errorMessage(retire.error)}
        </p>
      )}

      {data.length === 0 ? (
        <p>{t("empty")}</p>
      ) : (
        // Seven columns do not fit a 393 px phone (§14). The table scrolls inside its own box, so
        // the page never scrolls sideways and carries the controls off-screen with it.
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("swatchLabel")}</th>
                <th className="py-2 text-start">{t("nameLabel")}</th>
                <th className="py-2 text-start">{t("finishLabel")}</th>
                <th className="py-2 text-start">{t("pricePerPressLabel")}</th>
                <th className="py-2 text-start">{t("remainingLabel")}</th>
                <th className="py-2 text-start">{t("statusLabel")}</th>
                <th className="py-2 text-start">{t("actionsLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((color) => (
                <tr key={color.id} className="border-b">
                  <td className="py-2">
                    <span
                      aria-hidden
                      className="inline-block h-6 w-6 rounded-full border"
                      style={{ backgroundColor: color.hex }}
                    />
                  </td>
                  <td className="py-2">{locale === "ar" ? color.name_ar : color.name_en}</td>
                  <td className="py-2">{t(`finishes.${color.finish}`)}</td>
                  <td className="py-2">{money(color.price_per_press)}</td>
                  <td className="py-2">
                    {metres(color.stock_length_mm)}
                    {/* §5.1: a colour with no roll left is still offered, but greyed out. */}
                    {color.stock_length_mm <= 0 && (
                      <span className="ms-2 text-xs text-neutral-500">{t("outOfStock")}</span>
                    )}
                  </td>
                  <td className="py-2">{color.is_active ? t("active") : t("inactive")}</td>
                  <td className="py-2">
                    <div className="flex items-center gap-3">
                      <button type="button" onClick={() => setEditing(color)} className="underline">
                        {t("edit")}
                      </button>
                      {color.is_active && (
                        <button
                          type="button"
                          onClick={() => retire.mutate(color.id)}
                          disabled={retire.isPending}
                          className="underline"
                        >
                          {t("retire")}
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
