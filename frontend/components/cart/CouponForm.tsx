"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";

// Coupon entry. Applying/removing is server-validated (Rule 4) — this only collects the code and
// reflects the applied one. When a coupon is on the cart it shows the code plus a remove button.
export function CouponForm({
  appliedCode,
  disabled,
  onApply,
  onRemove,
}: {
  appliedCode: string | null;
  disabled: boolean;
  onApply: (code: string) => void;
  onRemove: () => void;
}) {
  const t = useTranslations("Cart");
  const [code, setCode] = useState("");

  if (appliedCode) {
    return (
      <div className="flex items-center justify-between gap-4">
        <p>{t("couponApplied", { code: appliedCode })}</p>
        <button
          type="button"
          disabled={disabled}
          onClick={onRemove}
          className="rounded border px-3 py-1 text-sm disabled:opacity-40"
        >
          {t("removeCoupon")}
        </button>
      </div>
    );
  }

  return (
    <form
      className="flex items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        const trimmed = code.trim();
        if (trimmed) {
          onApply(trimmed);
        }
      }}
    >
      <label className="block flex-1">
        <span className="mb-1 block text-sm">{t("couponLabel")}</span>
        <input
          type="text"
          value={code}
          disabled={disabled}
          onChange={(event) => setCode(event.target.value)}
          className="w-full rounded border px-3 py-2"
        />
      </label>
      <button
        type="submit"
        disabled={disabled || code.trim() === ""}
        className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
      >
        {t("applyCoupon")}
      </button>
    </form>
  );
}
