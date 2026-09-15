"use client";

import { useTranslations } from "next-intl";

import type { PaymentMethod } from "../../lib/api/payments";
import type { CodInfo } from "../../lib/api/shipping";

// Payment-method selection (§10), narrowed by the caller to the methods that suit the chosen
// fulfilment: bank transfer (the dominant, first-class flow) for both, and cash where the goods change
// hands — cash on delivery for a delivery, cash on pickup for a pickup. The `card` stub is not
// offered. Paying cash on delivery adds nothing to the total; only the zone's order cap is surfaced,
// straight from the resolved zone (Rule 4). Logical Tailwind only (Rule 5).
export function PaymentMethods({
  methods,
  selected,
  onSelect,
  cod,
  money,
  disabled,
}: {
  methods: readonly PaymentMethod[];
  selected: PaymentMethod;
  onSelect: (method: PaymentMethod) => void;
  cod: CodInfo | null;
  money: (minor: number) => string;
  disabled: boolean;
}) {
  const t = useTranslations("Checkout");

  return (
    <ul className="space-y-2">
      {methods.map((method) => (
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
              {method === "cash_on_delivery" && cod?.max_total != null && (
                <span className="block text-sm text-gray-600">
                  {t("payment.codCap", { amount: money(cod.max_total) })}
                </span>
              )}
            </span>
          </label>
        </li>
      ))}
    </ul>
  );
}
