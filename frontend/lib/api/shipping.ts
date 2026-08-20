import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { CSRF_HEADER } from "./auth";
import { currencySchema } from "./cart";
import type { Locale } from "../../i18n/routing";

// Zod schemas mirroring the T5 shipping contract (backend/app/schemas/shipping.py). Given the
// session cart + a delivery address, the backend resolves the zone and prices each rate; every
// money field is integer minor units (dirham) recomputed server-side (Rule 2). Zone/rate names are
// locale-resolved by the backend — the client never sees a *_ar/*_en pair (§12).

export const shippingOptionSchema = z.object({
  rate_id: z.number().int(),
  method: z.string(),
  rate_type: z.string(),
  cost: z.number().int(),
  free_above_threshold: z.number().int().nullable().optional(),
});

export const codInfoSchema = z.object({
  surcharge: z.number().int(),
  max_total: z.number().int().nullable().optional(),
});

export const zoneRefSchema = z.object({
  id: z.number().int(),
  code: z.string(),
  name: z.string(),
});

export const shippingOptionsSchema = z.object({
  zone: zoneRefSchema,
  options: z.array(shippingOptionSchema),
  cod: codInfoSchema,
  subtotal: z.number().int(),
  currency: currencySchema,
});

export type ShippingOption = z.infer<typeof shippingOptionSchema>;
export type CodInfo = z.infer<typeof codInfoSchema>;
export type ShippingOptions = z.infer<typeof shippingOptionsSchema>;

// Resolve the shipping choices for the session cart delivered to (city, region). CSRF-guarded and
// session-scoped like the cart router; the goods subtotal the free-above-threshold decision uses is
// recomputed server-side (Rule 2), never sent by the client.
export function getShippingOptions(
  city: string,
  region: string,
  csrfToken: string,
  locale: Locale,
): Promise<ShippingOptions> {
  return apiFetch(`/shipping/options${queryString({ locale })}`, shippingOptionsSchema, {
    method: "POST",
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify({ city, region }),
  });
}
