"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";

import {
  PRINT_METHODS,
  createStoleColour,
  updateStoleColour,
  type AdminStoleColour,
  type PrintMethod,
  type StoleColourCreateInput,
} from "../../../lib/api/admin-configurator";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";

// Create or edit one `StoleColour` — a **fabric**, one of the two dimensions a stole is made of
// (SPEC §3, §11). The other is the cut; the pair the shop sells is a `StoleBase` row on the stoles
// screen, which is also where the price lives, because a price belongs to a colour *in a cut*
// rather than to either on its own.
//
// `allowed_methods` is the §5.1 rule this row carries: whether a fabric takes sublimation, vinyl or
// both is a property of the material, and the editor greys out a method the fabric refuses. Set it
// wrong and a customer is offered a press the shop cannot run — so it is a plain checkbox list
// rather than a default, and a colour may be saved with none while the shop finds out.
//
// No price field anywhere in this file, deliberately (Rule 2 and §4): what a stole costs is the
// pair's, and no arithmetic on it happens in a browser.

type FormState = {
  name_ar: string;
  name_en: string;
  hex: string;
  fabric_type: string;
  allowed_methods: PrintMethod[];
  is_active: boolean;
};

// A neutral mid-grey to start from — not a colour the shop sells, so nobody saves black by
// forgetting to touch the field (Rule 4). The same default the vinyl form uses, for the same
// reason.
const BLANK_HEX = "#808080";

function initialState(colour?: AdminStoleColour): FormState {
  return {
    name_ar: colour?.name_ar ?? "",
    name_en: colour?.name_en ?? "",
    hex: colour?.hex ?? BLANK_HEX,
    fabric_type: colour?.fabric_type ?? "",
    allowed_methods: colour ? [...colour.allowed_methods] : [],
    is_active: colour?.is_active ?? true,
  };
}

function toPayload(state: FormState): StoleColourCreateInput {
  return {
    name_ar: state.name_ar.trim(),
    name_en: state.name_en.trim(),
    hex: state.hex.trim(),
    fabric_type: state.fabric_type.trim(),
    // Sent in the platform's own order rather than the click order, so an unchanged set is an
    // unchanged array.
    allowed_methods: PRINT_METHODS.filter((method) => state.allowed_methods.includes(method)),
    is_active: state.is_active,
  };
}

export function StoleColourForm({
  colour,
  onDone,
}: {
  colour?: AdminStoleColour;
  onDone: () => void;
}) {
  const t = useTranslations("AdminConfigurator");
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const [state, setState] = useState<FormState>(() => initialState(colour));

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setState((prev) => ({ ...prev, [key]: value }));

  const toggleMethod = (method: PrintMethod, enabled: boolean) =>
    set(
      "allowed_methods",
      enabled
        ? [...state.allowed_methods, method]
        : state.allowed_methods.filter((entry) => entry !== method),
    );

  const mutation = useMutation({
    mutationFn: () => {
      const payload = toPayload(state);
      const csrf = csrfToken ?? "";
      return colour
        ? updateStoleColour(colour.id, payload, csrf)
        : createStoleColour(payload, csrf);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-stole-colours"] });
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
        {colour ? t("stoleColours.editTitle") : t("stoleColours.createTitle")}
      </h2>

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
              // The same shape the server validates, so a typo is refused here rather than after a
              // round trip.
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
          <span className="mb-1 block text-sm">{t("stoleColours.fabricType")}</span>
          {/* Free text, not a select: what the shop weaves in is its own vocabulary (Rule 4). */}
          <input
            type="text"
            required
            maxLength={64}
            value={state.fabric_type}
            onChange={(event) => set("fabric_type", event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>
      </div>

      <fieldset className="rounded border p-3">
        <legend className="px-1 text-sm">{t("stoleColours.methods")}</legend>
        <p className="mb-2 max-w-prose text-sm text-neutral-600">{t("stoleColours.methodsHint")}</p>
        <div className="flex flex-wrap items-center gap-4">
          {PRINT_METHODS.map((method) => (
            <label key={method} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={state.allowed_methods.includes(method)}
                onChange={(event) => toggleMethod(method, event.target.checked)}
              />
              <span>{t(`methods.${method}`)}</span>
            </label>
          ))}
        </div>
      </fieldset>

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
          {mutation.isPending ? t("saving") : colour ? t("save") : t("stoleColours.create")}
        </button>
        <button type="button" onClick={onDone} className="rounded border px-4 py-2">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
