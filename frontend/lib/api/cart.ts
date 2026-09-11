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

// A cart line is one of two shapes, and the mirror has to admit both (backend `CartItemOut`): a
// **variant** line carries the product/variant identity, a **design** line (a configured stole,
// Phase 3) carries the design identity and leaves every variant field null. `item_type` says which.
// Requiring the variant fields here — as this schema did until Phase-5 T15 — made every response
// containing a configured stole fail to parse, so adding one to the cart reported an error to a
// customer whose item had in fact been added, and the cart page then never loaded at all.
export const cartItemSchema = z.object({
  id: z.string(),
  item_type: z.string(),
  // Locale-resolved by the backend: the product name on a variant line, the stole name on a design
  // line.
  product_name: z.string().nullable(),
  quantity: z.number().int(),
  unit_price: z.number().int(),
  line_total: z.number().int(),
  components: z.array(priceComponentSchema),
  // §4's one-off charges on this line — `setup_fee`, and `rush_fee` when the cart asked for rush.
  // They are NOT per-unit: `line_total === unit_price * quantity + sum(line_components)`, so a
  // renderer must show them once on the line and never fold them into the components above.
  line_components: z.array(priceComponentSchema),
  // Variant lines.
  variant_id: z.number().int().nullable(),
  product_id: z.number().int().nullable(),
  product_slug: z.string().nullable(),
  variant_sku: z.string().nullable(),
  variant_attributes: z.record(z.string(), z.unknown()).nullable(),
  // Design lines (configured stoles).
  design_id: z.string().nullable(),
  stole_base_id: z.number().int().nullable(),
  method: z.string().nullable(),
  thumbnail_url: z.string().nullable(),
  // Personalised lines (§7 class rosters) — set *on top of* the design fields above, because the
  // master design is the stole being printed. Its presence is what makes `quantity` the roster's
  // row count rather than something a customer chose (phase-6 Q5), which is why the cart shows
  // "60 names" on this line and no stepper.
  personalization_set_id: z.string().nullable(),
  // Upload lines (§9, phase-7 T5) — set *on top of* the variant fields above, because the size
  // variant is what carries the price and the ordered dimensions. `artwork_acknowledged` is the
  // acknowledgement recorded on the asset — the server's computed warning set, never the client's
  // list (Rule 3) — so a customer returning to their cart sees what they actually accepted; null
  // means the file has never been acknowledged.
  uploaded_asset_id: z.string().nullable(),
  artwork_filename: z.string().nullable(),
  artwork_acknowledged: z.array(z.string()).nullable(),
});

export const cartSchema = z.object({
  id: z.string(),
  items: z.array(cartItemSchema),
  subtotal: z.number().int(),
  discount: z.number().int(),
  coupon_code: z.string().nullable(),
  // §4's rush-turnaround request — the cart's other order-level modifier beside the coupon. The
  // flag only; what it cost is on each design line's `line_components`.
  is_rush: z.boolean(),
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

// Add a §7 class roster as **one** line (§7 item 5). The set's id is the entire payload: the master
// design comes off the set, and **no quantity is sent** — a personalised line's quantity is the
// roster's row count and the server derives it (phase-6 Q5). An empty roster is refused with
// `personalization.set_empty` rather than becoming a line at a quantity nobody chose.
export function addPersonalizationSetToCart(
  setId: string,
  csrfToken: string,
  locale: Locale,
): Promise<Cart> {
  return apiFetch(
    `/cart/items${queryString({ locale })}`,
    cartSchema,
    jsonInit("POST", csrfToken, { personalization_set_id: setId }),
  );
}

// Add an §9 upload line (phase-7 T5): a **variant line plus an artwork reference** (D3/D10). The
// size variant prices it through the same tier ladder as any other variant (Rule 2/4) and the
// artwork is what makes it an upload line at all.
//
// `acknowledgedWarnings` is the customer's tick list, and it decides only whether the line is
// *accepted*. What gets recorded against the file is the warning set the **server** recomputes from
// the stored profile at the size actually ordered (Rule 3, §9) — a client that ticks a code the
// server never raised does not get it recorded. The same gate runs again inside the checkout
// transaction, so a file found infected or a threshold the shop moved in between is caught there.
//
// Six refusals, each with its own code: `cart.artwork_required`, `cart.artwork_not_allowed`,
// `cart.artwork_unavailable` (missing **or** another session's — the same generic 404 a foreign
// design answers), `cart.artwork_unreadable`, `cart.artwork_warnings_unacknowledged`, and
// `virusscan.infected`. All are worded in `Cart.errors`.
export function addCartUploadItem(
  params: {
    variantId: number;
    quantity: number;
    uploadedAssetId: string;
    acknowledgedWarnings: string[];
  },
  csrfToken: string,
  locale: Locale,
): Promise<Cart> {
  return apiFetch(
    `/cart/items${queryString({ locale })}`,
    cartSchema,
    jsonInit("POST", csrfToken, {
      variant_id: params.variantId,
      quantity: params.quantity,
      uploaded_asset_id: params.uploadedAssetId,
      acknowledged_warnings: params.acknowledgedWarnings,
    }),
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

// §4's `rush_fee(if requested)`. The flag lives on the cart beside the coupon, so the total shown
// here and the one checkout re-computes are the same number — and the response is the whole
// re-priced cart, so the fee appears without a second fetch. No amount is ever sent (Rule 2).
export function setRush(rush: boolean, csrfToken: string, locale: Locale): Promise<Cart> {
  return apiFetch(
    `/cart/rush${queryString({ locale })}`,
    cartSchema,
    jsonInit("PUT", csrfToken, { rush }),
  );
}
