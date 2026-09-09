"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";

import {
  createVariant,
  updateVariant,
  type AdminVariant,
  type VariantCreateInput,
} from "../../lib/api/admin";
import {
  ATTRIBUTE_KINDS,
  attributeRows,
  attributesFromRows,
  blankAttributeRow,
  type AttributeKind,
  type AttributeRow,
  type AttributeRowError,
} from "../../lib/admin/variant-attributes";
import { minorUnitsToMajor, signedMajorToMinorUnits } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../lib/hooks/useAuth";

// Create or edit one `ProductVariant` (SPEC §3, §11 "catalogue CRUD"). A variant is the thing a
// customer actually picks on a `standard` product page and the size an `upload` order is printed
// at, and its `stock_qty` is what bands that option in / low / out — so this form is the only
// place, other than the seed script, where a colour selling out is a fact the shop can record.
//
// Two conversions happen at this boundary. The price difference is typed in **LYD** and sent as
// signed integer **dirham** (§2 — money is never a float, and `price_delta` is the one money field
// whose contract is signed). The attributes dict is decomposed into typed rows and reassembled by
// `lib/admin/variant-attributes`, which is where the reasoning about JSON types lives. Neither is
// pricing math (Rule 2): the server owns every real price, and nothing here adds a delta to a base.
//
// **Stock is shown and edited raw, with no low-stock band.** The band the storefront draws is
// derived server-side against an `inventory.low_stock_threshold` `Setting` the admin catalogue API
// does not serve, and phase-7 T15 settled the general form of this: a threshold comparison written
// twice is a threshold comparison that eventually disagrees with itself.

type FormState = {
  sku: string;
  price_delta: string; // LYD in the field; signed dirham on the wire
  stock_qty: string;
  attributes: AttributeRow[];
};

function initialState(variant?: AdminVariant): FormState {
  return {
    sku: variant?.sku ?? "",
    price_delta: variant ? String(minorUnitsToMajor(variant.price_delta)) : "0",
    stock_qty: variant ? String(variant.stock_qty) : "0",
    attributes: variant ? attributeRows(variant.attributes) : [],
  };
}

export function VariantForm({
  productId,
  variant,
  onDone,
}: {
  productId: number;
  variant?: AdminVariant;
  onDone: () => void;
}) {
  const t = useTranslations("Admin");
  const errorMessage = useApiErrorMessage();
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const [state, setState] = useState<FormState>(() => initialState(variant));
  // Row-level refusals from the attributes encoder, held separately from the mutation's error:
  // they are raised before anything is sent, and they point at a row rather than at the form.
  const [attributeErrors, setAttributeErrors] = useState<AttributeRowError[]>([]);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setState((prev) => ({ ...prev, [key]: value }));

  const setRow = (index: number, patch: Partial<AttributeRow>) =>
    set(
      "attributes",
      state.attributes.map((row, i) => (i === index ? { ...row, ...patch } : row)),
    );

  const mutation = useMutation({
    mutationFn: (payload: VariantCreateInput) => {
      const csrf = csrfToken ?? "";
      return variant
        ? updateVariant(productId, variant.id, payload, csrf)
        : createVariant(productId, payload, csrf);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-product", productId] });
      onDone();
    },
  });

  const submit = () => {
    const encoded = attributesFromRows(state.attributes);
    if (!encoded.ok) {
      // Refuse here rather than sending a corrected payload (§13.1): a value typed as a number
      // that is not one is a question for the shop, not something to quietly store as text.
      setAttributeErrors(encoded.errors);
      return;
    }
    setAttributeErrors([]);
    mutation.mutate({
      sku: state.sku.trim(),
      attributes: encoded.attributes,
      price_delta: signedMajorToMinorUnits(state.price_delta),
      stock_qty: Number(state.stock_qty),
    });
  };

  const reasonFor = (index: number) =>
    attributeErrors.find((error) => error.index === index)?.reason;

  return (
    <form
      className="space-y-4 rounded border p-4"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <h3 className="text-lg font-bold">{variant ? t("editVariant") : t("createVariant")}</h3>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <label className="block">
          <span className="mb-1 block text-sm">{t("sku")}</span>
          <input
            type="text"
            dir="ltr"
            required
            maxLength={64}
            value={state.sku}
            onChange={(event) => set("sku", event.target.value)}
            className="w-full rounded border px-3 py-2 font-mono"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("priceDelta")}</span>
          <input
            type="number"
            step="0.001"
            required
            value={state.price_delta}
            onChange={(event) => set("price_delta", event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("stockQty")}</span>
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

      <fieldset className="space-y-3">
        <legend className="text-sm font-semibold">{t("attributesTitle")}</legend>
        <p className="max-w-prose text-sm text-neutral-600">{t("attributesHint")}</p>

        {state.attributes.length === 0 && <p className="text-sm">{t("noAttributes")}</p>}

        {state.attributes.map((row, index) => {
          const reason = reasonFor(index);
          return (
            <div key={index} className="space-y-1">
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_auto_2fr_auto]">
                <label className="block">
                  <span className="mb-1 block text-xs">{t("attributeKey")}</span>
                  <input
                    type="text"
                    dir="ltr"
                    value={row.key}
                    onChange={(event) => setRow(index, { key: event.target.value })}
                    className="w-full rounded border px-2 py-1 font-mono"
                  />
                </label>

                <label className="block">
                  <span className="mb-1 block text-xs">{t("attributeType")}</span>
                  <select
                    value={row.kind}
                    onChange={(event) =>
                      setRow(index, { kind: event.target.value as AttributeKind })
                    }
                    className="w-full rounded border px-2 py-1"
                  >
                    {ATTRIBUTE_KINDS.map((kind) => (
                      <option key={kind} value={kind}>
                        {t(`attributeTypes.${kind}`)}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block">
                  <span className="mb-1 block text-xs">{t("attributeValue")}</span>
                  <input
                    type="text"
                    // A label is written in whichever language it is in, so the value field takes
                    // the page's own direction; a key, a number and a JSON fragment do not.
                    dir={row.kind === "text" ? undefined : "ltr"}
                    value={row.value}
                    onChange={(event) => setRow(index, { value: event.target.value })}
                    className="w-full rounded border px-2 py-1"
                  />
                </label>

                <div className="flex items-end">
                  <button
                    type="button"
                    onClick={() =>
                      set(
                        "attributes",
                        state.attributes.filter((_, i) => i !== index),
                      )
                    }
                    className="rounded border px-2 py-1"
                  >
                    {t("remove")}
                  </button>
                </div>
              </div>
              {reason && (
                <p className="text-sm text-red-600" role="alert">
                  {t(`attributeErrors.${reason}`)}
                </p>
              )}
            </div>
          );
        })}

        <button
          type="button"
          onClick={() => set("attributes", [...state.attributes, blankAttributeRow()])}
          className="rounded border px-3 py-1"
        >
          {t("addAttribute")}
        </button>
      </fieldset>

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
          {mutation.isPending ? t("saving") : variant ? t("saveVariant") : t("addVariant")}
        </button>
        <button type="button" onClick={onDone} className="rounded border px-4 py-2">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
