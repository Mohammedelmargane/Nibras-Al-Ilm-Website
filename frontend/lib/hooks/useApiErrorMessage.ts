"use client";

import { useTranslations } from "next-intl";

import { ApiError } from "../api/client";

// Resolves a thrown error into a localized admin message. The backend reports failures as machine
// codes (e.g. `admin.price_tier_invalid`); message keys can't contain dots (next-intl reads them
// as nesting), so a code maps to `Admin.errors.<code with dots→underscores>`, falling back to
// `Admin.errors.generic` for unknown/unmapped codes and non-API errors (Rule: no literals).
export function useApiErrorMessage() {
  const t = useTranslations("Admin.errors");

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
