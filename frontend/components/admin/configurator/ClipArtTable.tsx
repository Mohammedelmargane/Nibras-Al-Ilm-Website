"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { deactivateClipArt, type AdminClipArt } from "../../../lib/api/admin-configurator";
import { adminClipArtQuery } from "../../../lib/api/queries";
import { formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import { ClipArtForm } from "./ClipArtForm";
import type { Locale } from "../../../i18n/routing";

// The §11 clip-art inventory: every `ClipArt` mark, retired rows included (the customer's picker
// shows only active ones, so this is the only place a retired mark is visible to bring back).
//
// **The thumbnail is the row, not a picture of it.** `svg_path` holds the normalised, closed-contour
// path in millimetres that the sanitiser produced — the uploaded document was discarded — so the
// mark is drawn straight from the column with no fetch and no `<img src>`, exactly as the
// customer's `ClipArtPicker` draws it. That makes this preview worth more than a decoration: it is
// the one thing on the screen that says the sanitiser kept the drawing recognisable, which a name
// and a byte count cannot.
//
// Retiring is a soft delete, and it has to be: a saved canvas carries only a `clipArtId` and the
// server re-resolves this row's geometry on every quote, proof and print run (Rule 3), so removing
// the row would take a customer's placed mark with it.

// Enough of the sha256 to tell two marks apart at a glance, matching `FontTable`. The full value is
// not a thing anyone reads off a screen, and the row it belongs to is the record.
const HASH_PREFIX_LENGTH = 12;

export function ClipArtTable() {
  const t = useTranslations("AdminConfigurator");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const { data, isPending, isError } = useQuery(adminClipArtQuery());

  // `null` = nothing open; `"new"` = the upload form; a row = editing that row.
  const [editing, setEditing] = useState<AdminClipArt | "new" | null>(null);

  const numeralSystem = numeralSystemForLocale(locale);
  const millimetres = (mm: number) =>
    t("millimetres", { millimetres: formatNumber(mm, { locale, numeralSystem }) });

  const retire = useMutation({
    mutationFn: (id: number) => deactivateClipArt(id, csrfToken ?? ""),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-clip-art"] });
      await queryClient.invalidateQueries({ queryKey: ["configurator-clip-art"] });
    },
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
        <h1 className="text-2xl font-bold">{t("clipArt.title")}</h1>
        <button
          type="button"
          onClick={() => setEditing("new")}
          className="rounded bg-black px-3 py-2 text-white"
        >
          {t("clipArt.new")}
        </button>
      </div>
      <p className="mb-4 max-w-prose text-sm text-neutral-600">{t("clipArt.intro")}</p>

      {editing !== null && (
        <div className="mb-6">
          <ClipArtForm
            key={editing === "new" ? "new" : editing.id}
            mark={editing === "new" ? undefined : editing}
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
        <p>{t("clipArt.empty")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("clipArt.markLabel")}</th>
                <th className="py-2 text-start">{t("nameLabel")}</th>
                <th className="py-2 text-start">{t("clipArt.categoryLabel")}</th>
                <th className="py-2 text-start">{t("clipArt.extentLabel")}</th>
                <th className="py-2 text-start">{t("clipArt.hashLabel")}</th>
                <th className="py-2 text-start">{t("statusLabel")}</th>
                <th className="py-2 text-start">{t("actionsLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((mark) => (
                <tr key={mark.id} className="border-b">
                  <td className="py-2">
                    {/* The geometry the row actually holds, in its own millimetre viewBox — the
                        same drawing the customer's picker inserts. Decorative to a screen reader:
                        the name is the next cell along. */}
                    <svg
                      viewBox={`0 0 ${mark.view_width_mm} ${mark.view_height_mm}`}
                      className="h-10 w-10 text-neutral-800"
                      aria-hidden
                      preserveAspectRatio="xMidYMid meet"
                    >
                      <path d={mark.svg_path} fill="currentColor" />
                    </svg>
                  </td>
                  <td className="py-2">{locale === "ar" ? mark.name_ar : mark.name_en}</td>
                  <td className="py-2">{mark.category}</td>
                  <td className="py-2 text-sm">
                    {t("clipArt.extent", {
                      width: millimetres(mark.view_width_mm),
                      height: millimetres(mark.view_height_mm),
                    })}
                  </td>
                  <td className="py-2 font-mono text-xs" dir="ltr">
                    {mark.content_sha256.slice(0, HASH_PREFIX_LENGTH)}
                  </td>
                  <td className="py-2">{mark.is_active ? t("active") : t("inactive")}</td>
                  <td className="py-2">
                    <div className="flex items-center gap-3">
                      <button type="button" onClick={() => setEditing(mark)} className="underline">
                        {t("edit")}
                      </button>
                      {mark.is_active && (
                        <button
                          type="button"
                          onClick={() => retire.mutate(mark.id)}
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
