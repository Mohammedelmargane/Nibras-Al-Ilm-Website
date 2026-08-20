"use client";

import { useTranslations } from "next-intl";

import { PAYMENT_METHODS, type PaymentMethod } from "../../lib/api/payments";
import type { CodInfo } from "../../lib/api/shipping";

// Payment-method selection (§10): bank transfer (the dominant, first-class flow), cash on delivery
// (with the zone's surcharge/cap surfaced), and cash on pickup. The `card` stub is not offered.
// COD terms come straight from the resolved zone (Rule 4). Logical Tailwind only (Rule 5).
export function PaymentMethods({
  selected,
  onSelect,
  cod,
  money,
  disabled,
}: {
  selected: PaymentMethod;
  onSelect: (method: PaymentMethod) => void;
  cod: CodInfo;
  money: (minor: number) => string;
  disabled: boolean;
}) {
  const t = useTranslations("Checkout");

  return (
    <ul className="space-y-2">
      {PAYMENT_METHODS.map((method) => (
        <li key={method}>
          <label className="flex items-start gap-3 rounded border px-4 py-3">
            <input
              type="radio"
              name="payment-method"
              className="mt-1"
              checked={selected === method}
              disabled={disabled}
              onChange={() => onSelect(method)}
            />
            <span>
              <span className="block">{t(`payment.${method}`)}</span>
              {method === "cash_on_delivery" && (
                <span className="block text-sm text-gray-600">
                  {cod.surcharge > 0
                    ? t("payment.codSurcharge", { amount: money(cod.surcharge) })
                    : t("payment.codNoSurcharge")}
                  {cod.max_total != null
                    ? ` · ${t("payment.codCap", { amount: money(cod.max_total) })}`
                    : ""}
                </span>
              )}
            </span>
          </label>
        </li>
      ))}
    </ul>
  );
}
