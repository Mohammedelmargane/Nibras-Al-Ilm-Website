"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import {
  createStole,
  updateStole,
  type AdminStole,
  type AdminStoleColour,
  type AdminStoleStyle,
  type StoleCreateInput,
} from "../../../lib/api/admin-configurator";
import { majorToMinorUnits, minorUnitsToMajor } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import type { Locale } from "../../../i18n/routing";

// Offer one **pair**: this fabric colour, cut in this style, at its own price (SPEC §3, §11).
//
// The price lives here rather than on either dimension because that is where the shop's money
// actually sits — a maroon standard stole and a maroon three-place stole are different garments
// with different costs, and the same cut in a different fabric is another price again. One row per
// pair (`uq_stole_base_colour_style`): two prices for one garment is not a catalogue, so re-offering
// a pair answers `admin.stole_pair_taken` rather than quietly making the quote path choose.
//
// The price is typed in **LYD** and sent as integer **dirham** (§2 — money is never a float). That
// is view-layer parsing at the boundary, not arithmetic on a price: what a configured stole costs
// is recomputed server-side on every quote (Rule 2).

type FormState = {
  stole_colour_id: string;
  stole_style_id: string;
  base_price: string; // LYD in the field; dirham on the wire
  stock_qty: string;
  is_active: boolean;
};

function initialState(stole?: AdminStole): FormState {
  return {
    stole_colour_id: stole ? String(stole.stole_colour_id) : "",
    stole_style_id: stole ? String(stole.stole_style_id) : "",
    base_price: stole ? String(minorUnitsToMajor(stole.base_price)) : "",
    stock_qty: stole ? String(stole.stock_qty) : "0",
    is_active: stole?.is_active ?? true,
  };
}

function toPayload(state: FormState): StoleCreateInput {
  return {
    stole_colour_id: Number(state.stole_colour_id),
    stole_style_id: Number(state.stole_style_id),
    base_price: majorToMinorUnits(state.base_price),
    stock_qty: Number(state.stock_qty),
    is_active: state.is_active,
  };
}

export function StoleForm({
  stole,
  colours,
  styles,
  onDone,
}: {
  stole?: AdminStole;
  colours: AdminStoleColour[];
  styles: AdminStoleStyle[];
  onDone: () => void;
}) {
  const t = useTranslations("AdminConfigurator");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const [state, setState] = useState<FormState>(() => initialState(stole));

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setState((prev) => ({ ...prev, [key]: value }));

  const mutation = useMutation({
    mutationFn: () => {
      const payload = toPayload(state);
      const csrf = csrfToken ?? "";
      return stole ? updateStole(stole.id, payload, csrf) : createStole(payload, csrf);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-stoles"] });
      onDone();
    },
  });

  const label = (row: { name_ar: string; name_en: string }) =>
    locale === "ar" ? row.name_ar : row.name_en;

  // Retired dimensions stay selectable when they are the pair's *current* value, so opening a row
  // does not silently re-point it at something else; they are otherwise not offered.
  const offered = <T extends { id: number; is_active: boolean }>(rows: T[], current: string) =>
    rows.filter((row) => row.is_active || String(row.id) === current);

  return (
    <form
      className="space-y-4 rounded border p-4"
      onSubmit={(event) => {
        event.preventDefault();
        mutation.mutate();
      }}
    >
      <h2 className="text-lg font-bold">
        {stole ? t("stoles.editTitle") : t("stoles.createTitle")}
      </h2>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-sm">{t("stoles.colour")}</span>
          <select
            required
            value={state.stole_colour_id}
            onChange={(event) => set("stole_colour_id", event.target.value)}
            className="w-full rounded border px-3 py-2"
          >
            <option value="">{t("stoles.choose")}</option>
            {offered(colours, state.stole_colour_id).map((colour) => (
              <option key={colour.id} value={String(colour.id)}>
                {label(colour)}
              </option>
            ))}
          </select>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("stoles.style")}</span>
          <select
            required
            value={state.stole_style_id}
            onChange={(event) => set("stole_style_id", event.target.value)}
            className="w-full rounded border px-3 py-2"
          >
            <option value="">{t("stoles.choose")}</option>
            {offered(styles, state.stole_style_id).map((style) => (
              <option key={style.id} value={String(style.id)}>
                {label(style)}
              </option>
            ))}
          </select>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("stoles.basePrice")}</span>
          <input
            type="number"
            min={0}
            step="0.001"
            required
            value={state.base_price}
            onChange={(event) => set("base_price", event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("stoles.stockQty")}</span>
          <input
            type="number"
            min={0}
            step={1}
            required
            value={state.stock_qty}
            onChange={(event) => set("stock_qty", event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>
      </div>

      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={state.is_active}
          onChange={(event) => set("is_active", event.target.checked)}
        />
        <span>{t("isActive")}</span>
      </label>

      {mutation.isError && (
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
          {mutation.isPending ? t("saving") : stole ? t("save") : t("stoles.create")}
        </button>
        <button type="button" onClick={onDone} className="rounded border px-4 py-2">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
