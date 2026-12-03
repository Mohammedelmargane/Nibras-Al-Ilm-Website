import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { CSRF_HEADER } from "./auth";
import { currencySchema } from "./cart";
import type { Locale } from "../../i18n/routing";

// Zod schemas mirroring the T5 shipping contract (backend/app/schemas/shipping.py). For a delivery,
// the backend takes the session cart + a city, resolves the zone and prices its delivery rates;
// for an in-store pickup it takes no address and lists the pickup rates, with no zone and no COD
// terms. Every money field is integer minor units (dirham) recomputed server-side (Rule 2).
// Zone/rate names are locale-resolved by the backend — the client never sees a *_ar/*_en pair (§12).

export const shippingOptionSchema = z.object({
  rate_id: z.number().int(),
  method: z.string(),
  rate_type: z.string(),
  cost: z.number().int(),
  free_above_threshold: z.number().int().nullable().optional(),
});

// Cash on delivery adds nothing to the total; the zone's order cap is its only term.
export const codInfoSchema = z.object({
  max_total: z.number().int().nullable().optional(),
});

export const zoneRefSchema = z.object({
  id: z.number().int(),
  code: z.string(),
  name: z.string(),
});

export const shippingOptionsSchema = z.object({
  // Both null for a pickup: no zone is resolved and cash on delivery does not apply.
  zone: zoneRefSchema.nullable(),
  options: z.array(shippingOptionSchema),
  cod: codInfoSchema.nullable(),
  subtotal: z.number().int(),
  currency: currencySchema,
});

// The shop's delivery table as the checkout's city list reads it (T42): each city named in the
// request's language with its fee, and the fee for any city the list does not name. `name` is the
// value sent back as the address city — the server resolves the same zone from it.
export const deliveryCitySchema = z.object({
  name: z.string(),
  fee: z.number().int(),
});

export const deliveryCitiesSchema = z.object({
  cities: z.array(deliveryCitySchema),
  // Null when the shop delivers only to the cities listed.
  other: z.object({ fee: z.number().int() }).nullable(),
  currency: currencySchema,
});

export type ShippingOption = z.infer<typeof shippingOptionSchema>;
export type CodInfo = z.infer<typeof codInfoSchema>;
export type ShippingOptions = z.infer<typeof shippingOptionsSchema>;
export type DeliveryCities = z.infer<typeof deliveryCitiesSchema>;

// A delivery is asked about for a city; a pickup is asked about with none.
export type ShippingOptionsRequest =
  | { fulfilment: "delivery"; city: string }
  | { fulfilment: "pickup" };

// The cities the shop delivers to, for the checkout's city list. Session-scoped like the rest of
// the shipping router, so it is only asked once a storefront session exists.
export function getDeliveryCities(locale: Locale): Promise<DeliveryCities> {
  return apiFetch(`/shipping/cities${queryString({ locale })}`, deliveryCitiesSchema);
}

// Resolve the shipping choices for the session cart. CSRF-guarded and session-scoped like the cart
// router; the goods subtotal the free-above-threshold decision uses is recomputed server-side
// (Rule 2), never sent by the client.
export function getShippingOptions(
  request: ShippingOptionsRequest,
  csrfToken: string,
  locale: Locale,
): Promise<ShippingOptions> {
  return apiFetch(`/shipping/options${queryString({ locale })}`, shippingOptionsSchema, {
    method: "POST",
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify(request),
  });
}
