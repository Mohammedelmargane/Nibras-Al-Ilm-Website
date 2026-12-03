"use client";

import { useTranslations } from "next-intl";

import type { PriceBreakdown } from "../../lib/api/checkout";

// Shown on a §4 409: the server re-priced to a different total. We display the **server's** fresh
// breakdown (never the client's stale figures, Rule 2) and require an explicit re-confirm before
// re-submitting. `grandTotal` is the full checkout total (goods + shipping); the pricing
// `breakdown.grand_total` excludes shipping, so shipping = grandTotal − breakdown.grand_total.
// Logical Tailwind only (Rule 5).
export function PriceChangedNotice({
  breakdown,
  grandTotal,
  money,
  onConfirm,
  disabled,
}: {
  breakdown: PriceBreakdown;
  grandTotal: number;
  money: (minor: number) => string;
  onConfirm: () => void;
  disabled: boolean;
}) {
  const t = useTranslations("Checkout");
  const tCart = useTranslations("Cart");
  const shipping = grandTotal - breakdown.grand_total;

  return (
    <div className="space-y-4 rounded border border-amber-400 bg-amber-50 p-4" role="alert">
      <div>
        <p className="font-semibold">{t("priceChanged.title")}</p>
        <p className="text-sm">{t("priceChanged.explanation")}</p>
      </div>

      <dl className="space-y-2">
        <div className="flex justify-between gap-4">
          <dt>{tCart("subtotal")}</dt>
          <dd>{money(breakdown.subtotal)}</dd>
        </div>
        {breakdown.discount > 0 && (
          <div className="flex justify-between gap-4 text-green-700">
            <dt>
              {tCart("discount")}
              {breakdown.coupon_code ? ` (${breakdown.coupon_code})` : ""}
            </dt>
            <dd>-{money(breakdown.discount)}</dd>
          </div>
        )}
        <div className="flex justify-between gap-4">
          <dt>{tCart("tax")}</dt>
          <dd>{money(breakdown.tax)}</dd>
        </div>
        <div className="flex justify-between gap-4">
          <dt>{tCart("shipping")}</dt>
          <dd>{money(shipping)}</dd>
        </div>
        <div className="flex justify-between gap-4 border-t pt-2 text-lg font-bold">
          <dt>{tCart("grandTotal")}</dt>
          <dd>{money(grandTotal)}</dd>
        </div>
      </dl>

      <button
        type="button"
        onClick={onConfirm}
        disabled={disabled}
        className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
      >
        {t("priceChanged.confirm")}
      </button>
    </div>
  );
}
