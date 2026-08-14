"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { replacePriceTiers, type AdminPriceTier, type PriceTierInput } from "../../lib/api/admin";
import { majorToMinorUnits, minorUnitsToMajor } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../lib/hooks/useAuth";

// Editable quantity-price ladder (SPEC §11). The whole set is replaced in one PUT; the backend
// validates it as a unit (non-overlapping, ascending — 422 `admin.price_tier_invalid`), so there
// is no ladder math on the client (Rule 2). Prices are entered in LYD and converted to dirham.
type Row = { min_qty: string; max_qty: string; unit_price: string };

function toRow(tier: AdminPriceTier): Row {
  return {
    min_qty: String(tier.min_qty),
    max_qty: tier.max_qty === null ? "" : String(tier.max_qty),
    unit_price: String(minorUnitsToMajor(tier.unit_price)),
  };
}

export function PriceTierEditor({
  productId,
  tiers,
}: {
  productId: number;
  tiers: AdminPriceTier[];
}) {
  const t = useTranslations("Admin");
  const errorMessage = useApiErrorMessage();
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const [rows, setRows] = useState<Row[]>(() => tiers.map(toRow));

  const update = (index: number, key: keyof Row, value: string) =>
    setRows((prev) => prev.map((row, i) => (i === index ? { ...row, [key]: value } : row)));
  const addRow = () =>
    setRows((prev) => [...prev, { min_qty: "", max_qty: "", unit_price: "" }]);
  const removeRow = (index: number) =>
    setRows((prev) => prev.filter((_, i) => i !== index));

  const mutation = useMutation({
    mutationFn: () => {
      const payload: PriceTierInput[] = rows.map((row) => ({
        min_qty: Number(row.min_qty),
        max_qty: row.max_qty.trim() === "" ? null : Number(row.max_qty),
        unit_price: majorToMinorUnits(Number(row.unit_price)),
      }));
      return replacePriceTiers(productId, payload, csrfToken ?? "");
    },
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["admin-product", productId] }),
  });

  return (
    <section>
      <h2 className="mb-2 text-lg font-semibold">{t("priceTiersTitle")}</h2>
      <table className="w-full text-start">
        <thead>
          <tr className="border-b">
            <th className="py-1 text-start">{t("minQty")}</th>
            <th className="py-1 text-start">{t("maxQty")}</th>
            <th className="py-1 text-start">{t("unitPrice")}</th>
            <th className="py-1 text-start">{t("actionsLabel")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} className="border-b">
              <td className="py-1 pe-2">
                <input
                  type="number"
                  min={1}
                  value={row.min_qty}
                  onChange={(event) => update(index, "min_qty", event.target.value)}
                  className="w-full rounded border px-2 py-1"
                />
              </td>
              <td className="py-1 pe-2">
                <input
                  type="number"
                  min={1}
                  placeholder={t("openEndedPlaceholder")}
                  value={row.max_qty}
                  onChange={(event) => update(index, "max_qty", event.target.value)}
                  className="w-full rounded border px-2 py-1"
                />
              </td>
              <td className="py-1 pe-2">
                <input
                  type="number"
                  min={0}
                  step="0.001"
                  value={row.unit_price}
                  onChange={(event) => update(index, "unit_price", event.target.value)}
                  className="w-full rounded border px-2 py-1"
                />
              </td>
              <td className="py-1">
                <button
                  type="button"
                  onClick={() => removeRow(index)}
                  className="rounded border px-2 py-1"
                >
                  {t("remove")}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="mt-3 flex items-center gap-3">
        <button type="button" onClick={addRow} className="rounded border px-3 py-1">
          {t("addTier")}
        </button>
        <button
          type="button"
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending}
          className="rounded bg-black px-3 py-1 text-white"
        >
          {t("saveTiers")}
        </button>
      </div>

      {mutation.isError && (
        <p className="mt-2 text-sm text-red-600" role="alert">
          {errorMessage(mutation.error)}
        </p>
      )}
    </section>
  );
}
