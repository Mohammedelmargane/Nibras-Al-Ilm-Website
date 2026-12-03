"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { deactivateFont, type AdminFont } from "../../../lib/api/admin-configurator";
import { adminFontsQuery } from "../../../lib/api/queries";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import { formatMoney, numeralSystemForLocale } from "../../../lib/format/numerals";
import { designFontAssets, loadDesignFonts } from "../../../lib/fonts/design-fonts";
import { FontForm } from "./FontForm";
import type { Locale } from "../../../i18n/routing";

// The §11 font inventory: every `DesignFont`, retired rows included.
//
// A family here is used by three tiers from the same binary — the text tool offers it, the canvas
// shapes with it, and the server measures, validates and prints with it — so what this screen adds
// is not a label but a *metric*. That is why the identity hash is on the table rather than hidden:
// it is the value ADR-001's two-tier guard compares, and the one thing that says the face the press
// will use is the face the customer designed against.
//
// Retiring is a soft delete, and it has to be: a saved design names its font by family, and that
// design is still quoted, proofed and printed after the shop stops offering the family.

// Enough of the sha256 to tell two faces apart at a glance; the full value is not a thing anyone
// reads off a screen, and the row it belongs to is the record.
const HASH_PREFIX_LENGTH = 12;

export function FontTable() {
  const t = useTranslations("AdminConfigurator");
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const { data, isPending, isError } = useQuery(adminFontsQuery());
  const locale = useLocale() as Locale;
  const money = (minorUnits: number) =>
    formatMoney(minorUnits, { locale, numeralSystem: numeralSystemForLocale(locale) });

  // `null` = nothing open; `"new"` = the upload form; a row = editing that row.
  const [editing, setEditing] = useState<AdminFont | "new" | null>(null);

  // Register every listed family as a `FontFace` so the name column can be drawn in its own face.
  // That preview is the only one worth having on this screen: a family that does not render as
  // itself is one the browser could not load, which is precisely what the customer's canvas would
  // hit next. `loadDesignFonts` rather than `designFontsReady` — nothing here is *measured*, so the
  // canvas shorthands the latter waits on would be work for no reader — and a failure is silent
  // because the fallback face is the signal.
  useEffect(() => {
    if (!data) return;
    void loadDesignFonts(designFontAssets(data)).catch(() => undefined);
  }, [data]);

  const retire = useMutation({
    mutationFn: (id: number) => deactivateFont(id, csrfToken ?? ""),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-fonts"] });
      await queryClient.invalidateQueries({ queryKey: ["configurator-fonts"] });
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
        <h1 className="text-2xl font-bold">{t("fonts.title")}</h1>
        <button
          type="button"
          onClick={() => setEditing("new")}
          className="rounded bg-black px-3 py-2 text-white"
        >
          {t("fonts.new")}
        </button>
      </div>
      <p className="mb-4 max-w-prose text-sm text-neutral-600">{t("fonts.intro")}</p>

      {editing !== null && (
        <div className="mb-6">
          <FontForm
            key={editing === "new" ? "new" : editing.id}
            font={editing === "new" ? undefined : editing}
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
        <p>{t("fonts.empty")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("fonts.familyLabel")}</th>
                <th className="py-2 text-start">{t("fonts.arabicLabel")}</th>
                <th className="py-2 text-start">{t("fonts.licensingLabel")}</th>
                <th className="py-2 text-start">{t("fonts.hashLabel")}</th>
                <th className="py-2 text-start">{t("statusLabel")}</th>
                <th className="py-2 text-start">{t("actionsLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((font) => (
                <tr key={font.id} className="border-b">
                  <td className="py-2" dir="ltr">
                    {/* Drawn in its own face, which is the only preview that means anything here:
                        if the family does not render as itself, the browser could not load it and
                        neither can the canvas. */}
                    <span style={{ fontFamily: `"${font.family_name}"` }}>{font.family_name}</span>
                  </td>
                  <td className="py-2">{font.supports_arabic ? t("yes") : t("no")}</td>
                  <td className="py-2">
                    {/* A licence-free family reads as a dash, not as a price of zero: §4 calls the
                        term optional, and "we pay nothing for this face" is what the shop needs to
                        see at a glance. */}
                    {font.licensing_fee > 0 ? money(font.licensing_fee) : t("none")}
                  </td>
                  <td className="py-2 font-mono text-xs" dir="ltr">
                    {font.file_sha256 ? font.file_sha256.slice(0, HASH_PREFIX_LENGTH) : t("none")}
                  </td>
                  <td className="py-2">{font.is_active ? t("active") : t("inactive")}</td>
                  <td className="py-2">
                    <div className="flex items-center gap-3">
                      <button type="button" onClick={() => setEditing(font)} className="underline">
                        {t("edit")}
                      </button>
                      {font.is_active && (
                        <button
                          type="button"
                          onClick={() => retire.mutate(font.id)}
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
