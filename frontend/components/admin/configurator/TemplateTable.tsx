"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { deactivateTemplate, type AdminTemplate } from "../../../lib/api/admin-configurator";
import { adminStolesQuery, adminTemplatesQuery } from "../../../lib/api/queries";
import { formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import { TemplateForm } from "./TemplateForm";
import type { Locale } from "../../../i18n/routing";

// The §11 template library: every `DesignTemplate`, retired rows included.
//
// A template is a design the shop already made, promoted — so unlike every other screen in this
// section it holds no field the admin typed for the *product itself*. The stole, the method and the
// geometry were read off a real saved design at create; what is editable here is how it is
// presented (names, category, order) and whether it is offered at all.
//
// **The stored canvas is not drawn here.** It is a re-editing record, never a print file (Rule 1),
// and the honest preview of a template is the thumbnail the source design carried — so a template
// with no artwork yet shows a named tile rather than a rendering this screen invented. Real
// thumbnails are a shop deliverable; the row says plainly when one is missing.
//
// The stole a template was authored on is shown as its id joined against the stole list, for the
// same reason `StoleTable` joins: the API carries the reference and the screen has the lists, so
// nothing is denormalised that would then need keeping in step. It is read-only — changing it would
// mean re-arting, which is a new template.

export function TemplateTable() {
  const t = useTranslations("AdminConfigurator");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const { data, isPending, isError } = useQuery(adminTemplatesQuery());
  // Only to tell the admin which stole a template was authored on; a template whose stole was
  // retired is still listed here (it stops being *offered*, which is the customer list's job).
  const stoles = useQuery(adminStolesQuery());

  // `null` = nothing open; `"new"` = the promote form; a row = editing that row.
  const [editing, setEditing] = useState<AdminTemplate | "new" | null>(null);

  const numeralSystem = numeralSystemForLocale(locale);

  const retire = useMutation({
    mutationFn: (id: number) => deactivateTemplate(id, csrfToken ?? ""),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-templates"] });
      await queryClient.invalidateQueries({ queryKey: ["configurator-templates"] });
    },
  });

  if (isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }
  if (isError) {
    return <p className="p-6 text-red-600">{t("errors.generic")}</p>;
  }

  const stoleExists = (id: number) => stoles.data?.some((stole) => stole.id === id) ?? false;

  return (
    <main className="p-6">
      <div className="mb-4 flex items-center justify-between">
        <h1 className="text-2xl font-bold">{t("templates.title")}</h1>
        <button
          type="button"
          onClick={() => setEditing("new")}
          className="rounded bg-black px-3 py-2 text-white"
        >
          {t("templates.new")}
        </button>
      </div>
      <p className="mb-4 max-w-prose text-sm text-neutral-600">{t("templates.intro")}</p>

      {editing !== null && (
        <div className="mb-6">
          <TemplateForm
            key={editing === "new" ? "new" : editing.id}
            template={editing === "new" ? undefined : editing}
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
        <p>{t("templates.empty")}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("templates.thumbnailLabel")}</th>
                <th className="py-2 text-start">{t("nameLabel")}</th>
                <th className="py-2 text-start">{t("templates.categoryLabel")}</th>
                <th className="py-2 text-start">{t("templates.stoleLabel")}</th>
                <th className="py-2 text-start">{t("templates.methodLabel")}</th>
                <th className="py-2 text-start">{t("templates.sortOrderLabel")}</th>
                <th className="py-2 text-start">{t("statusLabel")}</th>
                <th className="py-2 text-start">{t("actionsLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((template) => {
                const name = locale === "ar" ? template.name_ar : template.name_en;
                return (
                  <tr key={template.id} className="border-b">
                    <td className="py-2">
                      {/* Plain <img>: a template thumbnail is an absolute storage URL, like a
                          catalogue image, and `designs/` is deliberately not a signed prefix
                          (phase-7 T9). Same treatment as the customer's picker. */}
                      {template.thumbnail_url ? (
                        <img
                          src={template.thumbnail_url}
                          alt=""
                          className="h-12 w-12 rounded bg-neutral-100 object-contain"
                        />
                      ) : (
                        <span className="text-sm text-neutral-500">
                          {t("templates.noThumbnail")}
                        </span>
                      )}
                    </td>
                    <td className="py-2">{name}</td>
                    <td className="py-2">{template.category}</td>
                    <td className="py-2 text-sm">
                      {/* A retired or deleted stole is called out rather than shown as a bare id:
                          the template still lists here, but it is no longer offerable, and the id
                          alone would not say why. */}
                      {stoles.isPending
                        ? t("loading")
                        : stoleExists(template.stole_base_id)
                          ? t("templates.stole", {
                              id: formatNumber(template.stole_base_id, { locale, numeralSystem }),
                            })
                          : t("templates.stoleMissing")}
                    </td>
                    <td className="py-2">{t(`methods.${template.method}`)}</td>
                    <td className="py-2">
                      {formatNumber(template.sort_order, { locale, numeralSystem })}
                    </td>
                    <td className="py-2">{template.is_active ? t("active") : t("inactive")}</td>
                    <td className="py-2">
                      <div className="flex items-center gap-3">
                        <button
                          type="button"
                          onClick={() => setEditing(template)}
                          className="underline"
                        >
                          {t("edit")}
                        </button>
                        {template.is_active && (
                          <button
                            type="button"
                            onClick={() => retire.mutate(template.id)}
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
