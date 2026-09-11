"use client";

import { useTranslations } from "next-intl";

// §4's `rush_fee(if requested)` — the cart's other order-level modifier, beside the coupon.
//
// **A checkbox, not a price input.** What rush costs is the `pricing.rush_fee` Setting the server
// reads on the next re-price (Rule 2/4); nothing about the amount travels from here, and a shop
// with no such row simply charges nothing for the tick. The flag is stored on the cart rather than
// carried to checkout so the total the customer confirms and the total checkout recomputes come
// from the same input — otherwise every rush purchase would trip the §4 409 re-confirm.
//
// The fee itself is shown where it is charged: on each configured line's `line_components`, once
// per line and never multiplied by the quantity. So this control states the request and the lines
// state the money, which is also why there is no amount to render here even when it is on.
export function RushToggle({
  isRush,
  disabled,
  onChange,
}: {
  isRush: boolean;
  disabled: boolean;
  onChange: (rush: boolean) => void;
}) {
  const t = useTranslations("Cart");

  return (
    <div className="space-y-1">
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={isRush}
          disabled={disabled}
          onChange={(event) => onChange(event.target.checked)}
        />
        <span>{t("rushLabel")}</span>
      </label>
      <p className="max-w-prose text-sm text-gray-600">{t("rushHint")}</p>
    </div>
  );
}
