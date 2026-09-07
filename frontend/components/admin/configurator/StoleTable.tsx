"use client";

import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { deactivateStole, type AdminStole } from "../../../lib/api/admin-configurator";
import {
  adminStoleColoursQuery,
  adminStoleStylesQuery,
  adminStolesQuery,
} from "../../../lib/api/queries";
import { formatMoney, formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import { StoleForm } from "./StoleForm";
import type { Locale } from "../../../i18n/routing";

// The §11 stole matrix: every pair the shop offers — a fabric colour cut in a style, at its own
// price. **This is the screen that makes a stole purchasable**; the other two only describe its
// dimensions, and a colour or a cut with no row here reaches no customer.
//
// Three queries, because a pair carries two ids and its labels live on the rows they point at. The
// API deliberately does not denormalise them: a colour renamed on its own screen would otherwise
// have two spellings, one of them stale.
//
// Money is display-only here (Rule 2) — the price shown is the stored `base_price`, rendered in the
// locale's own numerals, and what a *configured* stole costs is the server's quote.

export function StoleTable() {
  const t = useTranslations("AdminConfigurator");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const [stoles, colours, styles] = useQueries({
    queries: [adminStolesQuery(), adminStoleColoursQuery(), adminStoleStylesQuery()],
  });

  const [editing, setEditing] = useState<AdminStole | "new" | null>(null);

  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minorUnits: number) => formatMoney(minorUnits, { locale, numeralSystem });
  const count = (value: number) => formatNumber(value, { locale, numeralSystem });

  const retire = useMutation({
    mutationFn: (id: number) => deactivateStole(id, csrfToken ?? ""),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin-stoles"] }),
  });

  if (stoles.isPending || colours.isPending || styles.isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }
  if (stoles.isError || colours.isError || styles.isError) {
    return <p className="p-6 text-red-600">{t("errors.generic")}</p>;
  }

  const name = (row: { name_ar: string; name_en: string } | undefined) =>
    // A pair whose dimension is missing is not a state the API can produce (the FK is RESTRICT), so
    // this is a placeholder for an impossible row rather than a case to handle.
    row === undefined ? t("stoles.unknownDimension") : locale === "ar" ? row.name_ar : row.name_en;

  const colourById = new Map(colours.data.map((colour) => [colour.id, colour]));
  const styleById = new Map(styles.data.map((style) => [style.id, style]));

  return (
    <main className="p-6">
      <div className="mb-4 flex items-center justify-between">
        <h1 className="text-2xl font-bold">{t("stoles.title")}</h1>
        <button
          type="button"
          onClick={() => setEditing("new")}
          className="rounded bg-black px-3 py-2 text-white"
        >
          {t("stoles.new")}
        </button>
      </div>
      <p className="mb-4 max-w-prose text-sm text-neutral-600">{t("stoles.intro")}</p>

      {editing !== null && (
        <div className="mb-6">
          <StoleForm
            key={editing === "new" ? "new" : editing.id}
            stole={editing === "new" ? undefined : editing}
            colours={colours.data}
            styles={styles.data}
            onDone={() => setEditing(null)}
          />
        </div>
      )}

      {retire.isError && (
        <p className="mb-4 text-sm text-red-600" role="alert">
          {errorMessage(retire.error)}
        </p>
      )}

      {stoles.data.length === 0 ? (
        <p>{t("stoles.empty")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("swatchLabel")}</th>
                <th className="py-2 text-start">{t("stoles.colourLabel")}</th>
                <th className="py-2 text-start">{t("stoles.styleLabel")}</th>
                <th className="py-2 text-start">{t("stoles.priceLabel")}</th>
                <th className="py-2 text-start">{t("stoles.stockLabel")}</th>
                <th className="py-2 text-start">{t("statusLabel")}</th>
                <th className="py-2 text-start">{t("actionsLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {stoles.data.map((stole) => {
                const colour = colourById.get(stole.stole_colour_id);
                return (
                  <tr key={stole.id} className="border-b">
                    <td className="py-2">
                      <span
                        aria-hidden
                        className="inline-block h-6 w-6 rounded-full border"
                        style={{ backgroundColor: colour?.hex }}
                      />
                    </td>
                    <td className="py-2">{name(colour)}</td>
                    <td className="py-2">{name(styleById.get(stole.stole_style_id))}</td>
                    <td className="py-2">{money(stole.base_price)}</td>
                    <td className="py-2">{count(stole.stock_qty)}</td>
                    <td className="py-2">{stole.is_active ? t("active") : t("inactive")}</td>
                    <td className="py-2">
                      <div className="flex items-center gap-3">
                        <button
                          type="button"
                          onClick={() => setEditing(stole)}
                          className="underline"
                        >
                          {t("edit")}
                        </button>
                        {stole.is_active && (
                          <button
                            type="button"
                            onClick={() => retire.mutate(stole.id)}
                            disabled={retire.isPending}
                            className="underline"
                          >
                            {t("retire")}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
