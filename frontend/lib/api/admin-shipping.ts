import { z } from "zod";

import { apiFetch } from "./client";
import { CSRF_HEADER } from "./auth";
import { currencySchema } from "./cart";

// Zod mirror of the admin delivery-city contract (backend/app/schemas/admin_shipping.py, T42): the
// table of cities the shop delivers to and the fee each is charged.
//
// `fee` is integer **dirham** on the wire (§2); the screen converts to and from LYD at its own
// boundary, the way every other admin money field does. `is_other` marks "any other city" — the fee
// for a city the table does not name — which the server refuses to switch off or delete.

export const shippingCitySchema = z.object({
  id: z.number().int(),
  name_ar: z.string(),
  name_en: z.string(),
  fee: z.number().int(),
  is_active: z.boolean(),
  is_other: z.boolean(),
});

export const shippingCityListSchema = z.object({
  cities: z.array(shippingCitySchema),
  currency: currencySchema,
});

export type ShippingCity = z.infer<typeof shippingCitySchema>;

/** A city's whole editable state — the body of both create and edit. */
export type ShippingCityInput = {
  name_ar: string;
  name_en: string;
  fee: number;
  is_active: boolean;
};

function jsonInit(method: string, csrfToken: string, body: ShippingCityInput): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify(body),
  };
}

export function listShippingCities(): Promise<z.infer<typeof shippingCityListSchema>> {
  return apiFetch("/admin/shipping/cities", shippingCityListSchema);
}

export function createShippingCity(
  input: ShippingCityInput,
  csrfToken: string,
): Promise<ShippingCity> {
  return apiFetch("/admin/shipping/cities", shippingCitySchema, jsonInit("POST", csrfToken, input));
}

// `PUT`: the request carries the city's whole editable state, and the response is what was stored.
export function updateShippingCity(
  id: number,
  input: ShippingCityInput,
  csrfToken: string,
): Promise<ShippingCity> {
  return apiFetch(`/admin/shipping/cities/${id}`, shippingCitySchema, jsonInit("PUT", csrfToken, input));
}

export function deleteShippingCity(id: number, csrfToken: string): Promise<unknown> {
  return apiFetch(`/admin/shipping/cities/${id}`, z.unknown(), {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}
