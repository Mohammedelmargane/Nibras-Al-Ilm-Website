"use client";

import { useTranslations } from "next-intl";

import { FULFILMENTS, type Fulfilment } from "../../lib/checkout/fulfilment";

// How the order leaves the shop (§10): delivered to an address, or collected in store. Asked before
// the address because the answer decides whether there is an address to ask for — and which cash
// payment method applies. Nothing is pre-selected: the customer states it. Strings from message
// files (§12); logical Tailwind only (Rule 5).
export function FulfilmentChoice({
  selected,
  onSelect,
  disabled,
}: {
  selected: Fulfilment | null;
  onSelect: (fulfilment: Fulfilment) => void;
  disabled: boolean;
}) {
  const t = useTranslations("Checkout");

  return (
    <fieldset className="space-y-4">
      <legend className="text-lg font-semibold">{t("sections.fulfilment")}</legend>
      <ul className="space-y-2">
        {FULFILMENTS.map((option) => (
          <li key={option}>
            <label className="flex items-start gap-3 rounded border px-4 py-3">
              <input
                type="radio"
                name="fulfilment"
                className="mt-1"
                checked={selected === option}
                disabled={disabled}
                onChange={() => onSelect(option)}
              />
              <span>
                <span className="block">{t(`fulfilment.${option}`)}</span>
                <span className="block text-sm text-gray-600">{t(`fulfilment.${option}Hint`)}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
    </fieldset>
  );
}
