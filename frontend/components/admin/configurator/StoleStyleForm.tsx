"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import {
  createStoleStyle,
  updateStoleStyle,
  type AdminStoleStyle,
  type CrossAlign,
} from "../../../lib/api/admin-configurator";
import { adminProductsQuery } from "../../../lib/api/queries";
import {
  blankPanel,
  repeatedRoles,
  toGeometryInput,
  type PanelFormState,
} from "../../../lib/admin/stole-style";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import { PanelListEditor } from "./PanelListEditor";
import type { Locale } from "../../../i18n/routing";

// A stole style's **labels and edges** — and, at create only, its geometry.
//
// The split is the API's, and the API's is D24's: `PATCH /stole-styles/{id}` carries no geometry at
// all, because moving a panel under a saved design silently changes where that design's ink lands,
// while renaming a cut changes nothing physical. So this form is always safe to save, including on
// a style customers have already designed on, and the print areas of an existing style are edited
// on their own form (`StoleStylePanelsForm`) which is the one that can be refused.
//
// At create there is no such split: a style with no panels has no print area, and
// `stole_layout.specs_of_style` refuses that rather than defaulting it — we would not know where
// the customer's ink goes. So the panel editor is embedded here for a new cut and posted in the
// same request.

const DEFAULT_CROSS_ALIGN: CrossAlign = "TOP";

export function StoleStyleForm({ style, onDone }: { style?: AdminStoleStyle; onDone: () => void }) {
  const t = useTranslations("AdminConfigurator");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  // The style's optional `PriceTier` edge (Phase-6 Q2). Only offered on this form, so the list is
  // fetched where it is used rather than by the table.
  const products = useQuery(adminProductsQuery());

  const [code, setCode] = useState(style?.code ?? "");
  const [nameAr, setNameAr] = useState(style?.name_ar ?? "");
  const [nameEn, setNameEn] = useState(style?.name_en ?? "");
  // "" is the "no volume discount" option — an unset edge, which is exactly the pre-Phase-6
  // behaviour, not a product with id 0.
  const [productId, setProductId] = useState(
    style?.product_id == null ? "" : String(style.product_id),
  );
  const [isActive, setIsActive] = useState(style?.is_active ?? true);

  // Create-only geometry. An existing style's panels are not touched here at all.
  const [panels, setPanels] = useState<PanelFormState[]>(() => [blankPanel()]);
  const [panelGapMm, setPanelGapMm] = useState("0");
  const [crossAlign, setCrossAlign] = useState<CrossAlign>(DEFAULT_CROSS_ALIGN);

  const mutation = useMutation({
    mutationFn: () => {
      const csrf = csrfToken ?? "";
      const details = {
        code: code.trim(),
        name_ar: nameAr.trim(),
        name_en: nameEn.trim(),
        product_id: productId === "" ? null : Number(productId),
        is_active: isActive,
      };
      return style
        ? updateStoleStyle(style.id, details, csrf)
        : createStoleStyle(
            { ...details, ...toGeometryInput(panels, panelGapMm, crossAlign) },
            csrf,
          );
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-stole-styles"] });
      onDone();
    },
  });

  return (
    <form
      className="space-y-4 rounded border p-4"
      onSubmit={(event) => {
        event.preventDefault();
        mutation.mutate();
      }}
    >
      <h2 className="text-lg font-bold">
        {style ? t("stoleStyles.editTitle") : t("stoleStyles.createTitle")}
      </h2>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-sm">{t("stoleStyles.code")}</span>
          <input
            type="text"
            dir="ltr"
            required
            maxLength={64}
            value={code}
            onChange={(event) => setCode(event.target.value)}
            className="w-full rounded border px-3 py-2 font-mono"
          />
          <span className="mt-1 block text-xs text-neutral-600">{t("stoleStyles.codeHint")}</span>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("stoleStyles.product")}</span>
          <select
            value={productId}
            onChange={(event) => setProductId(event.target.value)}
            className="w-full rounded border px-3 py-2"
          >
            <option value="">{t("stoleStyles.productNone")}</option>
            {(products.data ?? []).map((product) => (
              <option key={product.id} value={String(product.id)}>
                {locale === "ar" ? product.name_ar : product.name_en}
              </option>
            ))}
          </select>
          <span className="mt-1 block text-xs text-neutral-600">
            {t("stoleStyles.productHint")}
          </span>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("nameAr")}</span>
          <input
            type="text"
            dir="rtl"
            required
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
            value={nameEn}
            onChange={(event) => setNameEn(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>
      </div>

      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={isActive}
          onChange={(event) => setIsActive(event.target.checked)}
        />
        <span>{t("isActive")}</span>
      </label>

      {style ? (
        <p className="max-w-prose text-sm text-neutral-600">{t("stoleStyles.geometryElsewhere")}</p>
      ) : (
        <PanelListEditor
          panels={panels}
          onPanelsChange={setPanels}
          panelGapMm={panelGapMm}
          onPanelGapChange={setPanelGapMm}
          crossAlign={crossAlign}
          onCrossAlignChange={setCrossAlign}
        />
      )}

      {mutation.isError && (
        <p className="text-sm text-red-600" role="alert">
          {errorMessage(mutation.error)}
        </p>
      )}

      <div className="flex items-center gap-2">
        <button
          type="submit"
          // A repeated role is only reachable on the create path, where the panels are part of this
          // request; the editor has already said which role is doubled.
          disabled={mutation.isPending || (!style && repeatedRoles(panels).length > 0)}
          className="rounded bg-black px-4 py-2 text-white disabled:opacity-50"
        >
          {mutation.isPending ? t("saving") : style ? t("save") : t("stoleStyles.create")}
        </button>
        <button type="button" onClick={onDone} className="rounded border px-4 py-2">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
