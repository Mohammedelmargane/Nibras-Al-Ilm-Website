"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { deleteVariant, type AdminProduct, type AdminVariant } from "../../lib/api/admin";
import { summariseAttributes } from "../../lib/admin/variant-attributes";
import { formatMoney, formatNumber, numeralSystemForLocale } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../lib/hooks/useAuth";
import { VariantForm } from "./VariantForm";
import type { Locale } from "../../i18n/routing";

// The §11 variants panel on the product editor — the surface this task exists to build.
//
// The Phase-1 T6 API has been able to create, edit and delete variants since 2026-08-14 and
// nothing in the dashboard called it, so a product's SKUs, sizes and stock could only be changed
// with an HTTP client or by re-running the seed. §11 asks for "catalogue CRUD"; a variant is
// catalogue, and on a `standard` product it is the *only* thing a customer can put in a cart
// (Phase-2 Q1: every purchasable standard product must have at least one).
//
// Rows are addressed one at a time, unlike the price-tier ladder next door, which is replaced
// whole: a tier is a rule about quantity and only makes sense as a set, while a variant is a
// sellable thing with its own SKU, its own stock and, once sold, order lines that name it.
//
// Money and counts here are display-only (Rule 2), through the shared formatters, and the stock
// column is the raw number with no band drawn over it (see `VariantForm` for why).

export function VariantEditor({ product }: { product: AdminProduct }) {
  const t = useTranslations("Admin");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage();
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  // `null` = nothing open; `"new"` = the create form; a row = editing that row.
  const [editing, setEditing] = useState<AdminVariant | "new" | null>(null);
  // The row whose delete is awaiting a second press. A variant delete is irreversible and takes
  // any cart line holding it with it, so it asks first — inline, in the row, because no browser
  // dialog exists anywhere in this codebase and one would not be translatable if it did.
  const [confirming, setConfirming] = useState<number | null>(null);

  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minorUnits: number) => formatMoney(minorUnits, { locale, numeralSystem });
  const count = (value: number) => formatNumber(value, { locale, numeralSystem });

  const remove = useMutation({
    mutationFn: (variantId: number) => deleteVariant(product.id, variantId, csrfToken ?? ""),
    onSuccess: async () => {
      setConfirming(null);
      await queryClient.invalidateQueries({ queryKey: ["admin-product", product.id] });
    },
  });

  return (
    <section>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{t("variantsTitle")}</h2>
        <button
          type="button"
          onClick={() => {
            setConfirming(null);
            setEditing("new");
          }}
          className="rounded bg-black px-3 py-2 text-white"
        >
          {t("newVariant")}
        </button>
      </div>
      <p className="mb-4 max-w-prose text-sm text-neutral-600">{t("variantsIntro")}</p>

      {editing !== null && (
        <div className="mb-6">
          <VariantForm
            key={editing === "new" ? "new" : editing.id}
            productId={product.id}
            variant={editing === "new" ? undefined : editing}
            onDone={() => setEditing(null)}
          />
        </div>
      )}

      {remove.isError && (
        <p className="mb-4 text-sm text-red-600" role="alert">
          {errorMessage(remove.error)}
        </p>
      )}

      {product.variants.length === 0 ? (
        <div className="space-y-1">
          <p>{t("noVariants")}</p>
          {/* Not a warning about this screen but about the storefront: a standard product with no
              variant renders no add-to-cart control at all, which reads as a broken page rather
              than as missing data. Said here, where it can be fixed. */}
          {product.type === "standard" && (
            <p className="max-w-prose text-sm text-neutral-600">{t("noVariantsHint")}</p>
          )}
        </div>
      ) : (
        // Five columns, one of which is free-form JSONB, do not fit a 393 px phone (§14). The
        // table scrolls inside its own box so the page never scrolls sideways and carries the
        // controls off-screen with it.
        <div className="overflow-x-auto">
          <table className="w-full text-start">
            <thead>
              <tr className="border-b">
                <th className="py-2 text-start">{t("sku")}</th>
                <th className="py-2 text-start">{t("attributesLabel")}</th>
                <th className="py-2 text-start">{t("priceDeltaLabel")}</th>
                <th className="py-2 text-start">{t("stockLabel")}</th>
                <th className="py-2 text-start">{t("actionsLabel")}</th>
              </tr>
            </thead>
            <tbody>
              {product.variants.map((variant) => {
                const summary = summariseAttributes(variant.attributes);
                return (
                  <tr key={variant.id} className="border-b">
                    <td className="py-2 font-mono" dir="ltr">
                      {variant.sku}
                    </td>
                    <td className="py-2 text-sm">
                      {summary === "" ? (
                        <span className="text-neutral-500">{t("noAttributes")}</span>
                      ) : (
                        summary
                      )}
                    </td>
                    <td className="py-2">{money(variant.price_delta)}</td>
                    <td className="py-2">{count(variant.stock_qty)}</td>
                    <td className="py-2">
                      {confirming === variant.id ? (
                        <div className="flex flex-wrap items-center gap-3">
                          <span className="text-sm">{t("confirmDeleteVariant")}</span>
                          <button
                            type="button"
                            onClick={() => remove.mutate(variant.id)}
                            disabled={remove.isPending}
                            className="underline"
                          >
                            {t("confirmDelete")}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirming(null)}
                            className="underline"
                          >
                            {t("cancel")}
                          </button>
                        </div>
                      ) : (
                        <div className="flex flex-wrap items-center gap-3">
                          <button
                            type="button"
                            onClick={() => setEditing(variant)}
                            className="underline"
                          >
                            {t("edit")}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirming(variant.id)}
                            className="underline"
                          >
                            {t("deleteVariant")}
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
