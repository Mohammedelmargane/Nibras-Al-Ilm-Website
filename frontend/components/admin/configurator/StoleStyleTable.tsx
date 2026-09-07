"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { deactivateStoleStyle, type AdminStoleStyle } from "../../../lib/api/admin-configurator";
import { adminStoleStylesQuery } from "../../../lib/api/queries";
import { formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import { StoleStyleForm } from "./StoleStyleForm";
import { StoleStylePanelsForm } from "./StoleStylePanelsForm";
import type { Locale } from "../../../i18n/routing";

// The §11 inventory of **cuts**: every `StoleStyle` with its print areas, retired rows included.
//
// Two editors, because the API has two and for the reason it has two (phase-7 D24): a cut's labels
// are always editable, its geometry freezes the moment a design references it. Keeping them on
// separate buttons means the shop never loses a rename to a refusal it could not have predicted,
// and the table shows each style's print areas at their real millimetres so the difference between
// two cuts is visible without opening either.

type Editing =
  | { kind: "new" }
  | { kind: "details"; style: AdminStoleStyle }
  | { kind: "panels"; style: AdminStoleStyle }
  | null;

export function StoleStyleTable() {
  const t = useTranslations("AdminConfigurator");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const { data, isPending, isError } = useQuery(adminStoleStylesQuery());

  const [editing, setEditing] = useState<Editing>(null);

  const numeralSystem = numeralSystemForLocale(locale);
  const mm = (value: number) =>
    t("millimetres", { millimetres: formatNumber(value, { locale, numeralSystem }) });

  const retire = useMutation({
    mutationFn: (id: number) => deactivateStoleStyle(id, csrfToken ?? ""),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin-stole-styles"] }),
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
        <h1 className="text-2xl font-bold">{t("stoleStyles.title")}</h1>
        <button
          type="button"
          onClick={() => setEditing({ kind: "new" })}
          className="rounded bg-black px-3 py-2 text-white"
        >
          {t("stoleStyles.new")}
        </button>
      </div>
      <p className="mb-4 max-w-prose text-sm text-neutral-600">{t("stoleStyles.intro")}</p>

      {editing !== null && (
        <div className="mb-6">
          {editing.kind === "panels" ? (
            <StoleStylePanelsForm
              key={`panels-${editing.style.id}`}
              style={editing.style}
              onDone={() => setEditing(null)}
            />
          ) : (
            <StoleStyleForm
              key={editing.kind === "new" ? "new" : `details-${editing.style.id}`}
              style={editing.kind === "new" ? undefined : editing.style}
              onDone={() => setEditing(null)}
            />
          )}
        </div>
      )}

      {retire.isError && (
        <p className="mb-4 text-sm text-red-600" role="alert">
          {errorMessage(retire.error)}
        </p>
      )}

      {data.length === 0 ? (
        <p>{t("stoleStyles.empty")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("nameLabel")}</th>
                <th className="py-2 text-start">{t("stoleStyles.codeLabel")}</th>
                <th className="py-2 text-start">{t("stoleStyles.panelsLabel")}</th>
                <th className="py-2 text-start">{t("statusLabel")}</th>
                <th className="py-2 text-start">{t("actionsLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((style) => (
                <tr key={style.id} className="border-b align-top">
                  <td className="py-2">{locale === "ar" ? style.name_ar : style.name_en}</td>
                  <td className="py-2 font-mono text-sm" dir="ltr">
                    {style.code}
                  </td>
                  <td className="py-2">
                    {/* Panels in their stored order, which is their left-to-right order on the
                        canvas — so the list itself says how the cut is laid out. */}
                    <ul>
                      {style.panels.map((panel) => (
                        <li key={panel.id} className="whitespace-nowrap text-sm">
                          {t("stoleStyles.panelSummary", {
                            role: t(`panelRoles.${panel.role}`),
                            width: mm(panel.print_area_width_mm),
                            height: mm(panel.print_area_height_mm),
                          })}
                        </li>
                      ))}
                    </ul>
                  </td>
                  <td className="py-2">{style.is_active ? t("active") : t("inactive")}</td>
                  <td className="py-2">
                    <div className="flex items-center gap-3">
                      <button
                        type="button"
                        onClick={() => setEditing({ kind: "details", style })}
                        className="underline"
                      >
                        {t("edit")}
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditing({ kind: "panels", style })}
                        className="underline"
                      >
                        {t("stoleStyles.editPanels")}
                      </button>
                      {style.is_active && (
                        <button
                          type="button"
                          onClick={() => retire.mutate(style.id)}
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
