"use client";

import { useTranslations } from "next-intl";

import type { Cart } from "../../lib/api/cart";
import { orderTotal } from "../../lib/checkout/total";

// The order total the customer sees before placing the order. Every number is server-computed: the
// cart's own subtotal/discount/tax plus the selected shipping option's cost. The displayed total is
// a **hint** (Rule 2, §4) — the server re-prices at checkout and returns 409 if it disagrees.
// Logical Tailwind only (Rule 5).
export function OrderSummary({
  cart,
  shippingCost,
  money,
}: {
  cart: Cart;
  shippingCost: number | null;
  money: (minor: number) => string;
}) {
  const t = useTranslations("Checkout");
  const tCart = useTranslations("Cart");

  const hasShipping = shippingCost !== null;
  // The same one addition `CheckoutView` sends as `expected_grand_total`, so the number on this
  // screen and the number the server is asked to confirm cannot drift apart.
  const total = orderTotal(cart, shippingCost);

  return (
    <dl className="space-y-2">
      <div className="flex justify-between gap-4">
        <dt>{tCart("subtotal")}</dt>
        <dd>{money(cart.subtotal)}</dd>
      </div>

      {cart.discount > 0 && (
        <div className="flex justify-between gap-4 text-green-700">
          <dt>
            {tCart("discount")}
            {cart.coupon_code ? ` (${cart.coupon_code})` : ""}
          </dt>
          <dd>-{money(cart.discount)}</dd>
        </div>
      )}

      {/* §4's rush request. Stated, not priced: the fee is already inside the subtotal above and
          itemised on the cart line that carries it, so repeating the amount here would read as a
          second charge. What the customer needs at this screen is that they are buying rush. */}
      {cart.is_rush && (
        <div className="flex justify-between gap-4">
          <dt>{tCart("rushLabel")}</dt>
          <dd>{t("summary.rushIncluded")}</dd>
        </div>
      )}

      <div className="flex justify-between gap-4">
        <dt>{tCart("tax")}</dt>
        <dd>{money(cart.tax)}</dd>
      </div>

      <div className="flex justify-between gap-4">
        <dt>{tCart("shipping")}</dt>
        <dd>{hasShipping ? money(shippingCost) : t("summary.shippingPending")}</dd>
      </div>

      <div className="flex justify-between gap-4 border-t pt-2 text-lg font-bold">
        <dt>{tCart("grandTotal")}</dt>
        <dd>{money(total)}</dd>
      </div>
    </dl>
  );
}
