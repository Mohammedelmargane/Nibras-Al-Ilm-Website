"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { deactivateStoleColour, type AdminStoleColour } from "../../../lib/api/admin-configurator";
import { adminStoleColoursQuery } from "../../../lib/api/queries";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import { StoleColourForm } from "./StoleColourForm";
import type { Locale } from "../../../i18n/routing";

// The §11 fabric inventory: every `StoleColour`, retired rows included — the storefront offers only
// active ones, so this is the only place a retired fabric is visible to bring back.
//
// A fabric alone is not purchasable. What the customer picks is a **pair** — this colour cut in a
// style — which is the stoles screen; a colour with no pair anywhere simply never appears in the
// editor. That is the sentence the intro on this screen has to make true for the shop, because
// "I added the colour and nothing happened" is otherwise the obvious first failure.

export function StoleColourTable() {
  const t = useTranslations("AdminConfigurator");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const { data, isPending, isError } = useQuery(adminStoleColoursQuery());

  // `null` = nothing open; `"new"` = the create form; a row = editing that row.
  const [editing, setEditing] = useState<AdminStoleColour | "new" | null>(null);

  const retire = useMutation({
    mutationFn: (id: number) => deactivateStoleColour(id, csrfToken ?? ""),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin-stole-colours"] }),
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
        <h1 className="text-2xl font-bold">{t("stoleColours.title")}</h1>
        <button
          type="button"
          onClick={() => setEditing("new")}
          className="rounded bg-black px-3 py-2 text-white"
        >
          {t("stoleColours.new")}
        </button>
      </div>
      <p className="mb-4 max-w-prose text-sm text-neutral-600">{t("stoleColours.intro")}</p>

      {editing !== null && (
        <div className="mb-6">
          <StoleColourForm
            key={editing === "new" ? "new" : editing.id}
            colour={editing === "new" ? undefined : editing}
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
        <p>{t("stoleColours.empty")}</p>
      ) : (
        // The table scrolls inside its own box, so the page never scrolls sideways and carries the
        // controls off-screen with it (§14, mobile-first).
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("swatchLabel")}</th>
                <th className="py-2 text-start">{t("nameLabel")}</th>
                <th className="py-2 text-start">{t("stoleColours.fabricTypeLabel")}</th>
                <th className="py-2 text-start">{t("stoleColours.methodsLabel")}</th>
                <th className="py-2 text-start">{t("statusLabel")}</th>
                <th className="py-2 text-start">{t("actionsLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((colour) => (
                <tr key={colour.id} className="border-b">
                  <td className="py-2">
                    <span
                      aria-hidden
                      className="inline-block h-6 w-6 rounded-full border"
                      style={{ backgroundColor: colour.hex }}
                    />
                  </td>
                  <td className="py-2">{locale === "ar" ? colour.name_ar : colour.name_en}</td>
                  <td className="py-2">{colour.fabric_type}</td>
                  <td className="py-2">
                    {colour.allowed_methods.length === 0
                      ? // A fabric that permits no method is offered for no press at all — worth
                        // saying, rather than showing an empty cell that reads as a rendering bug.
                        t("stoleColours.noMethods")
                      : colour.allowed_methods
                          .map((method) => t(`methods.${method}`))
                          .join(t("listSeparator"))}
                  </td>
                  <td className="py-2">{colour.is_active ? t("active") : t("inactive")}</td>
                  <td className="py-2">
                    <div className="flex items-center gap-3">
                      <button
                        type="button"
                        onClick={() => setEditing(colour)}
                        className="underline"
                      >
                        {t("edit")}
                      </button>
                      {colour.is_active && (
                        <button
                          type="button"
                          onClick={() => retire.mutate(colour.id)}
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
