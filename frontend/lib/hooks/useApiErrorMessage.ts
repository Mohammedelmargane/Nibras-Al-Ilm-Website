"use client";

import { useTranslations } from "next-intl";

import { ApiError } from "../api/client";

// Resolves a thrown error into a localized message. The backend reports failures as machine codes
// (e.g. `admin.price_tier_invalid`, `cart.insufficient_stock`); message keys can't contain dots
// (next-intl reads them as nesting), so a code maps to `<namespace>.<code with dots→underscores>`.
// `namespace` defaults to the admin errors bag; the storefront cart passes `Cart.errors`.
//
// **Three steps, not one.** A code resolves against the surface's own bag first, then against the
// shared `DesignErrors` bag, then falls back to `<namespace>.generic`:
//
// 1. `<namespace>.<key>` — the surface's own wording, which can be better than neutral because it
//    knows where the customer is standing. The editor says "Move it inside and try again"; the cart
//    cannot, because there is nothing to move there.
// 2. `DesignErrors.<key>` — the ~27 `design.*` codes `services/design_validation` can raise, worded
//    without assuming a surface. `validate_design` runs on a quote, a save, a **cart re-price** and
//    again at checkout, so any of them can surface anywhere a design travels; before this bag
//    existed, `Configurator.errors` covered 12 of them and `Cart.errors` covered none, and every
//    other one reached the customer as "Something went wrong. Please try again." §13.1 requires the
//    server to "reject with a specific error", and discarding that specificity in the last step
//    wasted it.
// 3. `<namespace>.generic` — genuinely unknown codes and non-API errors (Rule: no literals).
//
// A surface that wants to override one design code just adds that key to its own bag; it wins by
// being step 1. Nothing has to be kept in step between the two.
const SHARED_DESIGN_ERRORS = "DesignErrors";

export function useApiErrorMessage(namespace = "Admin.errors") {
  const t = useTranslations(namespace);
  const shared = useTranslations(SHARED_DESIGN_ERRORS);

  return (error: unknown): string => {
    if (error instanceof ApiError && error.code) {
      const key = error.code.replace(/\./g, "_");
      if (t.has(key)) {
        return t(key);
      }
      if (shared.has(key)) {
        return shared(key);
      }
    }
    return t("generic");
  };
}
