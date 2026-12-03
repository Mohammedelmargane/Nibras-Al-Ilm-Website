"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";

import {
  VINYL_FINISHES,
  createVinylColor,
  updateVinylColor,
  vinylFinishSchema,
  type AdminVinylColor,
  type VinylColorCreateInput,
} from "../../../lib/api/admin-configurator";
import { metresToMillimetres, millimetresToMetres } from "../../../lib/format/length";
import { majorToMinorUnits, minorUnitsToMajor } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";

// Create or edit one `VinylColor` row (SPEC §11 "configurator inventory CRUD"). These rows *are*
// the §5.1 vinyl palette (Rule 4) — the swatch grid the customer sees is this table, so a colour
// added here reaches the editor with no deploy, which is the §15 claim this screen exists to make
// true for the shop rather than for an engineer.
//
// Two unit conversions happen at this boundary and nowhere else. The price is typed in **LYD** and
// sent as integer **dirham** (§2 — money is never a float), and the roll is typed in **metres**
// (§11's own noun, and what is printed on the roll) and sent as integer **millimetres**, which is
// what the column stores. Both are view-layer parsing, not arithmetic on a price (Rule 2).

// String-backed state so every input stays controlled; converted on submit.
type FormState = {
  name_ar: string;
  name_en: string;
  hex: string;
  finish: string;
  price_per_press: string; // LYD in the field; dirham on the wire
  stock_length: string; // metres in the field; millimetres on the wire
  is_active: boolean;
};

// A neutral mid-grey to start from: a default that is not a colour the shop sells, so nobody
// saves black by forgetting to touch the field (Rule 4 — no colour name is meaningful in code).
const BLANK_HEX = "#808080";

function initialState(color?: AdminVinylColor): FormState {
  return {
    name_ar: color?.name_ar ?? "",
    name_en: color?.name_en ?? "",
    hex: color?.hex ?? BLANK_HEX,
    finish: color?.finish ?? VINYL_FINISHES[0],
    price_per_press: color ? String(minorUnitsToMajor(color.price_per_press)) : "",
    stock_length: color ? String(millimetresToMetres(color.stock_length_mm)) : "",
    is_active: color?.is_active ?? true,
  };
}

function toPayload(state: FormState): VinylColorCreateInput {
  return {
    name_ar: state.name_ar.trim(),
    name_en: state.name_en.trim(),
    hex: state.hex.trim(),
    finish: vinylFinishSchema.parse(state.finish),
    price_per_press: majorToMinorUnits(state.price_per_press),
    stock_length_mm: metresToMillimetres(state.stock_length),
    is_active: state.is_active,
  };
}

export function VinylColorForm({
  color,
  onDone,
}: {
  color?: AdminVinylColor;
  onDone: () => void;
}) {
  const t = useTranslations("AdminConfigurator");
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const [state, setState] = useState<FormState>(() => initialState(color));

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setState((prev) => ({ ...prev, [key]: value }));

  const mutation = useMutation({
    mutationFn: () => {
      const payload = toPayload(state);
      const csrf = csrfToken ?? "";
      return color ? updateVinylColor(color.id, payload, csrf) : createVinylColor(payload, csrf);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-vinyl-colors"] });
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
      <h2 className="text-lg font-bold">{color ? t("editTitle") : t("createTitle")}</h2>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-sm">{t("nameAr")}</span>
          <input
            type="text"
            dir="rtl"
            required
            value={state.name_ar}
            onChange={(event) => set("name_ar", event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("nameEn")}</span>
          <input
            type="text"
            dir="ltr"
            required
            value={state.name_en}
            onChange={(event) => set("name_en", event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("hex")}</span>
          <span className="flex items-center gap-2">
            <input
              type="text"
              dir="ltr"
              required
              // "#RRGGBB" or "#RRGGBBAA" — the same shape the server validates, so a typo is
              // refused here rather than after a round trip.
              pattern="#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})"
              value={state.hex}
              onChange={(event) => set("hex", event.target.value)}
              className="w-full rounded border px-3 py-2 font-mono"
            />
            <span
              aria-hidden
              className="inline-block h-8 w-8 shrink-0 rounded border"
              style={{ backgroundColor: state.hex }}
            />
          </span>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("finish")}</span>
          <select
            value={state.finish}
            onChange={(event) => set("finish", event.target.value)}
            className="w-full rounded border px-3 py-2"
          >
            {VINYL_FINISHES.map((option) => (
              <option key={option} value={option}>
                {t(`finishes.${option}`)}
              </option>
            ))}
          </select>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("pricePerPress")}</span>
          <input
            type="number"
            min={0}
            step="0.001"
            required
            value={state.price_per_press}
            onChange={(event) => set("price_per_press", event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("stockLength")}</span>
          <input
            type="number"
            min={0}
            step="0.001"
            required
            value={state.stock_length}
            onChange={(event) => set("stock_length", event.target.value)}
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
          {mutation.isPending ? t("saving") : color ? t("save") : t("create")}
        </button>
        <button type="button" onClick={onDone} className="rounded border px-4 py-2">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
