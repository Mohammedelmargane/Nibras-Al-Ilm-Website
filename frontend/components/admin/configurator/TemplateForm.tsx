"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";

import {
  createTemplate,
  updateTemplate,
  type AdminTemplate,
  type TemplateUpdateInput,
} from "../../../lib/api/admin-configurator";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";

// Add or edit one `DesignTemplate` — §5.7's "pre-built stole designs a customer can load and edit".
//
// **Create names a design; it does not draw one** (Rule 3). This form carries no canvas, no stole
// and no method, because the server reads all three off the `Design` row the admin points at and
// copies them: shop catalogue content must never carry client-supplied geometry, and a design that
// was already saved in the editor was already validated there. The workflow the backend was built
// around is "design it in /configure, save it, then promote it", so the create form has exactly one
// field a normal admin screen would not: the source.
//
// **Where an admin gets that id.** The editor puts it in the address bar as `?design=<uuid>` when a
// design is saved or resumed, and that is the only place it is visible — so the field takes the
// whole pasted address as readily as a bare id, and pulls the UUID out. A field that accepted only
// the id would make the admin edit a URL by hand, which is a step that exists purely because the
// two surfaces were built separately.
//
// Only metadata is editable afterwards, the same split as clip art and fonts. Re-arting a template
// is a new template: a customer who loaded the old one holds a copy either way, so there is nothing
// to keep in step.
//
// A refusal can arrive as one of the ~27 shared `design.*` codes — the server re-validates the
// source design before writing the row, so "that design has text off the platen" is a thing this
// form can say. It needs no wording of its own for them: `useApiErrorMessage` falls through to the
// shared `DesignErrors` bag, which is exactly why that bag exists.

// A UUID anywhere in the pasted text — the id on its own, or the `?design=` parameter of a copied
// editor address. Case-insensitive because a browser may echo the address back either way.
const UUID_PATTERN = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

export function TemplateForm({
  template,
  onDone,
}: {
  template?: AdminTemplate;
  onDone: () => void;
}) {
  const t = useTranslations("AdminConfigurator");
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const [source, setSource] = useState("");
  const [nameAr, setNameAr] = useState(template?.name_ar ?? "");
  const [nameEn, setNameEn] = useState(template?.name_en ?? "");
  const [category, setCategory] = useState(template?.category ?? "");
  const [sortOrder, setSortOrder] = useState(String(template?.sort_order ?? 0));
  const [isActive, setIsActive] = useState(template?.is_active ?? true);
  // Set when the create path is submitted with something that holds no design id. Caught here
  // rather than posted, so the admin reads "that is not a design address" instead of a 422 whose
  // real meaning is that the request never named a design at all.
  const [badSource, setBadSource] = useState(false);

  const mutation = useMutation({
    mutationFn: () => {
      const csrf = csrfToken ?? "";
      if (template) {
        const payload: TemplateUpdateInput = {
          name_ar: nameAr.trim(),
          name_en: nameEn.trim(),
          category: category.trim(),
          sort_order: Number(sortOrder),
          is_active: isActive,
        };
        return updateTemplate(template.id, payload, csrf);
      }
      const designId = UUID_PATTERN.exec(source)?.[0];
      if (!designId) {
        setBadSource(true);
        return Promise.reject(new Error("no design id in the source field"));
      }
      return createTemplate(
        {
          design_id: designId,
          name_ar: nameAr.trim(),
          name_en: nameEn.trim(),
          category: category.trim(),
          sort_order: Number(sortOrder),
        },
        csrf,
      );
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-templates"] });
      // The customer's picker reads the same rows through the public list, keyed on locale and
      // category — drop the whole prefix, since a new template belongs in every entry that would
      // have matched it.
      await queryClient.invalidateQueries({ queryKey: ["configurator-templates"] });
      onDone();
    },
  });

  return (
    <form
      className="space-y-4 rounded border p-4"
      onSubmit={(event) => {
        event.preventDefault();
        setBadSource(false);
        mutation.mutate();
      }}
    >
      <h2 className="text-lg font-bold">
        {template ? t("templates.editTitle") : t("templates.createTitle")}
      </h2>

      {template ? (
        <p className="max-w-prose text-sm text-neutral-600">{t("templates.artworkFixed")}</p>
      ) : (
        <label className="block">
          <span className="mb-1 block text-sm">{t("templates.source")}</span>
          <input
            type="text"
            // An identifier or a URL: LTR whichever locale the admin is reading in.
            dir="ltr"
            required
            value={source}
            onChange={(event) => setSource(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
          <span className="mt-1 block max-w-prose text-xs text-neutral-600">
            {t("templates.sourceHint")}
          </span>
        </label>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-sm">{t("nameAr")}</span>
          <input
            type="text"
            dir="rtl"
            required
            maxLength={255}
            value={nameAr}
            onChange={(event) => setNameAr(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("nameEn")}</span>
          <input
            type="text"
            dir="ltr"
            required
            maxLength={255}
            value={nameEn}
            onChange={(event) => setNameEn(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("templates.category")}</span>
          <input
            type="text"
            required
            maxLength={64}
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
          <span className="mt-1 block text-xs text-neutral-600">{t("templates.categoryHint")}</span>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("templates.sortOrder")}</span>
          <input
            type="number"
            dir="ltr"
            required
            min={0}
            step={1}
            value={sortOrder}
            onChange={(event) => setSortOrder(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
          <span className="mt-1 block text-xs text-neutral-600">
            {t("templates.sortOrderHint")}
          </span>
        </label>
      </div>

      {template && (
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(event) => setIsActive(event.target.checked)}
          />
          <span>{t("isActive")}</span>
        </label>
      )}

      {badSource && (
        <p className="text-sm text-red-600" role="alert">
          {t("templates.sourceInvalid")}
        </p>
      )}
      {mutation.isError && !badSource && (
        <p className="text-sm text-red-600" role="alert">
          {errorMessage(mutation.error)}
        </p>
      )}

      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={mutation.isPending}
          className="rounded bg-black px-4 py-2 text-white"
        >
          {mutation.isPending ? t("saving") : template ? t("save") : t("templates.create")}
        </button>
        <button type="button" onClick={onDone} className="rounded border px-4 py-2">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
