"use client";

import { useTranslations } from "next-intl";

import { ApiError } from "../api/client";

// Resolves a thrown error into a localized message. The backend reports failures as machine codes
// (e.g. `admin.price_tier_invalid`, `cart.insufficient_stock`); message keys can't contain dots
// (next-intl reads them as nesting), so a code maps to `<namespace>.<code with dots→underscores>`,
// falling back to `<namespace>.generic` for unknown/unmapped codes and non-API errors (Rule: no
// literals). `namespace` defaults to the admin errors bag; the storefront cart passes `Cart.errors`.
export function useApiErrorMessage(namespace = "Admin.errors") {
  const t = useTranslations(namespace);

  return (error: unknown): string => {
    if (error instanceof ApiError && error.code) {
      const key = error.code.replace(/\./g, "_");
      if (t.has(key)) {
        return t(key);
      }
    }
    return t("generic");
  };
}
