import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { CSRF_HEADER } from "./auth";
import type { Locale } from "../../i18n/routing";

// Zod schemas mirroring the T4 cart contract (backend/app/schemas/cart.py). The cart is a display
// surface: every money field is integer minor units (dirham) computed server-side by the T3
// PricingService and passed straight through — no client pricing math (Rule 2 / §13.2). Product
// names are locale-resolved by the backend; the client sends no price of its own.

export const priceComponentSchema = z.object({
  code: z.string(),
  amount: z.number().int(),
});

export const currencySchema = z.object({
  code: z.string(),
  minor_unit_scale: z.number().int(),
});

export const cartItemSchema = z.object({
  id: z.string(),
  variant_id: z.number().int(),
  product_id: z.number().int(),
  product_slug: z.string(),
  product_name: z.string().nullable(),
  variant_sku: z.string(),
  variant_attributes: z.record(z.string(), z.unknown()),
  quantity: z.number().int(),
  unit_price: z.number().int(),
  line_total: z.number().int(),
  components: z.array(priceComponentSchema),
});

export const cartSchema = z.object({
  id: z.string(),
  items: z.array(cartItemSchema),
  subtotal: z.number().int(),
  discount: z.number().int(),
  coupon_code: z.string().nullable(),
  tax: z.number().int(),
  shipping: z.number().int(),
  grand_total: z.number().int(),
  currency: currencySchema,
});

export type PriceComponent = z.infer<typeof priceComponentSchema>;
export type Currency = z.infer<typeof currencySchema>;
export type CartItem = z.infer<typeof cartItemSchema>;
export type Cart = z.infer<typeof cartSchema>;

// JSON mutation with the CSRF token replayed in the configured header (§13.7), mirroring
// lib/api/admin.ts — the cart router is CSRF-guarded on its state-changing methods.
function jsonInit(method: string, csrfToken: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify(body),
  };
}

// The safe read: no CSRF, but still session-scoped (the cookie identifies the guest/user cart).
export function getCart(locale: Locale): Promise<Cart> {
  return apiFetch(`/cart${queryString({ locale })}`, cartSchema);
}

export function addCartItem(
  variantId: number,
  quantity: number,
  csrfToken: string,
  locale: Locale,
): Promise<Cart> {
  return apiFetch(
    `/cart/items${queryString({ locale })}`,
    cartSchema,
    jsonInit("POST", csrfToken, { variant_id: variantId, quantity }),
  );
}

// Add a configured-stole design line (Phase 3). The backend re-validates + re-prices the design
// server-side at the cart boundary (Rule 3/2, §13.1) — an invalid design → 422 `design.*`, an
// unowned/unavailable one → 404 `cart.design_unavailable`.
export function addCartDesignItem(
  designId: string,
  quantity: number,
  csrfToken: string,
  locale: Locale,
): Promise<Cart> {
  return apiFetch(
    `/cart/items${queryString({ locale })}`,
    cartSchema,
    jsonInit("POST", csrfToken, { design_id: designId, quantity }),
  );
}

export function updateCartItem(
  itemId: string,
  quantity: number,
  csrfToken: string,
  locale: Locale,
): Promise<Cart> {
  return apiFetch(
    `/cart/items/${encodeURIComponent(itemId)}${queryString({ locale })}`,
    cartSchema,
    jsonInit("PATCH", csrfToken, { quantity }),
  );
}

export function removeCartItem(
  itemId: string,
  csrfToken: string,
  locale: Locale,
): Promise<Cart> {
  return apiFetch(`/cart/items/${encodeURIComponent(itemId)}${queryString({ locale })}`, cartSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

export function applyCoupon(
  code: string,
  csrfToken: string,
  locale: Locale,
): Promise<Cart> {
  return apiFetch(
    `/cart/coupon${queryString({ locale })}`,
    cartSchema,
    jsonInit("POST", csrfToken, { code }),
  );
}

export function removeCoupon(csrfToken: string, locale: Locale): Promise<Cart> {
  return apiFetch(`/cart/coupon${queryString({ locale })}`, cartSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}
