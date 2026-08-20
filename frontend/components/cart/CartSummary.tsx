"use client";

import { useTranslations } from "next-intl";

import type { Cart } from "../../lib/api/cart";

// The order-level itemised breakdown (§4) — display-only, every number straight from the server
// (Rule 2). Shipping is 0 until an address is known at checkout, shown with a note to that effect.
export function CartSummary({ cart, money }: { cart: Cart; money: (minor: number) => string }) {
  const t = useTranslations("Cart");

  return (
    <dl className="space-y-2">
      <div className="flex justify-between gap-4">
        <dt>{t("subtotal")}</dt>
        <dd>{money(cart.subtotal)}</dd>
      </div>

      {cart.discount > 0 && (
        <div className="flex justify-between gap-4 text-green-700">
          <dt>
            {t("discount")}
            {cart.coupon_code ? ` (${cart.coupon_code})` : ""}
          </dt>
          <dd>-{money(cart.discount)}</dd>
        </div>
      )}

      <div className="flex justify-between gap-4">
        <dt>{t("tax")}</dt>
        <dd>{money(cart.tax)}</dd>
      </div>

      <div className="flex justify-between gap-4">
        <dt>{t("shipping")}</dt>
        <dd>{t("shippingNote")}</dd>
      </div>

      <div className="flex justify-between gap-4 border-t pt-2 text-lg font-bold">
        <dt>{t("grandTotal")}</dt>
        <dd>{money(cart.grand_total)}</dd>
      </div>
    </dl>
  );
}
