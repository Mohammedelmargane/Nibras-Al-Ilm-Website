"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { addCartItem } from "../../lib/api/cart";
import { cartQuery, sessionQuery } from "../../lib/api/queries";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { Link } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";
import type { ProductDetail } from "../../lib/api/catalogue";

// Add-to-cart control for the product page. Only rendered for purchasable standard products with
// variants (Q7). Bootstraps a storefront session for the CSRF token, posts the chosen variant +
// quantity, and on success seeds the cart cache and offers a link to the cart. Out-of-stock variants
// are disabled here for UX; the backend re-validates stock regardless (Rule 3). All strings from
// message files (§12); logical Tailwind (Rule 5); no client pricing (Rule 2).
export function AddToCartControl({ product }: { product: ProductDetail }) {
  const locale = useLocale() as Locale;
  const t = useTranslations("Product");
  const errorMessage = useApiErrorMessage("Cart.errors");
  const queryClient = useQueryClient();

  const purchasableVariants = product.variants.filter((v) => v.availability !== "out_of_stock");
  const [variantId, setVariantId] = useState(() => purchasableVariants[0]?.id ?? 0);
  const [quantity, setQuantity] = useState("1");

  const session = useQuery(sessionQuery());
  const csrfToken = session.data?.csrf_token ?? null;

  const addMutation = useMutation({
    mutationFn: () => addCartItem(variantId, Number(quantity), csrfToken ?? "", locale),
    onSuccess: (fresh) => {
      queryClient.setQueryData(cartQuery(locale).queryKey, fresh);
      void queryClient.invalidateQueries({ queryKey: ["cart"] });
    },
  });

  // Nothing sellable: no purchasable variant on this product.
  if (purchasableVariants.length === 0) {
    return <p className="text-gray-600">{t("outOfStock")}</p>;
  }

  const parsedQty = Number(quantity);
  const disabled =
    csrfToken === null ||
    addMutation.isPending ||
    variantId === 0 ||
    !Number.isInteger(parsedQty) ||
    parsedQty < 1;

  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (!disabled) {
          addMutation.mutate();
        }
      }}
    >
      <label className="block">
        <span className="mb-1 block text-sm">{t("chooseOption")}</span>
        <select
          value={variantId}
          onChange={(event) => setVariantId(Number(event.target.value))}
          className="w-full rounded border px-3 py-2"
        >
          {product.variants.map((variant) => (
            <option
              key={variant.id}
              value={variant.id}
              disabled={variant.availability === "out_of_stock"}
            >
              {variant.sku} — {t(`availability.${variant.availability}`)}
            </option>
          ))}
        </select>
      </label>

      <label className="block">
        <span className="mb-1 block text-sm">{t("quantity")}</span>
        <input
          type="number"
          min={1}
          step={1}
          value={quantity}
          onChange={(event) => setQuantity(event.target.value)}
          className="w-24 rounded border px-3 py-2"
        />
      </label>

      {addMutation.isError && (
        <p className="text-sm text-red-600" role="alert">
          {errorMessage(addMutation.error)}
        </p>
      )}

      {addMutation.isSuccess && (
        <p className="text-sm text-green-700">
          {t("added")}{" "}
          <Link href="/cart" className="underline">
            {t("viewCart")}
          </Link>
        </p>
      )}

      <button
        type="submit"
        disabled={disabled}
        className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
      >
        {t("addToCart")}
      </button>
    </form>
  );
}
