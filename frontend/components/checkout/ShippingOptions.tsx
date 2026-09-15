"use client";

import { useTranslations } from "next-intl";

import type { ShippingOption } from "../../lib/api/shipping";

// The shipping choices for the entered address (from T5). Each option's cost is server-computed
// (Rule 2) — pickup and a cleared free-above-threshold rate read 0. Method names arrive already
// locale-resolved; rate_type maps to a small message label. Logical Tailwind only (Rule 5).
export function ShippingOptions({
  options,
  selectedRateId,
  onSelect,
  money,
  disabled,
  emptyLabel,
}: {
  options: ShippingOption[];
  selectedRateId: number | null;
  onSelect: (rateId: number) => void;
  money: (minor: number) => string;
  disabled: boolean;
  // What to say when there is nothing to choose — "none for this address" and "no pickup today"
  // are different answers.
  emptyLabel: string;
}) {
  const t = useTranslations("Checkout");

  if (options.length === 0) {
    return <p>{emptyLabel}</p>;
  }

  return (
    <ul className="space-y-2">
      {options.map((option) => (
        <li key={option.rate_id}>
          <label className="flex items-center justify-between gap-4 rounded border px-4 py-3">
            <span className="flex items-center gap-3">
              <input
                type="radio"
                name="shipping-rate"
                checked={selectedRateId === option.rate_id}
                disabled={disabled}
                onChange={() => onSelect(option.rate_id)}
              />
              <span>
                <span className="block">{option.method}</span>
                <span className="block text-sm text-gray-600">
                  {t(`shipping.rateType.${option.rate_type}`)}
                </span>
              </span>
            </span>
            <span className="font-medium">
              {option.cost === 0 ? t("shipping.free") : money(option.cost)}
            </span>
          </label>
        </li>
      ))}
    </ul>
  );
}
