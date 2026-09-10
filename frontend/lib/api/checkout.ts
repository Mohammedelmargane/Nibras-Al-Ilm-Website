import { z } from "zod";

import { API_BASE_URL, ApiError, extractCode } from "./client";
import { CSRF_HEADER } from "./auth";
import { currencySchema, priceComponentSchema } from "./cart";
import type { PaymentMethod } from "./payments";

// Zod schemas mirroring the T8 checkout contract (backend/app/schemas/checkout.py). The request
// carries the customer identity (incl. the phone stored for §13.8 guest lookup), the delivery
// address, the chosen shipping rate, the payment method, and the client's **displayed** grand
// total. That total is a display hint only (Rule 2, §13.2): the server re-prices from scratch and
// returns 409 with a fresh breakdown if it disagrees (§4). Money is integer minor units (dirham).

export type CheckoutAddress = {
  recipient_name: string;
  phone: string;
  line1: string;
  line2?: string;
  city: string;
  region: string;
  notes?: string;
};

export type CheckoutRequest = {
  customer_name: string;
  customer_email?: string;
  customer_phone: string;
  language: "ar" | "en";
  shipping_address: CheckoutAddress;
  shipping_rate_id: number;
  payment_method: PaymentMethod;
  expected_grand_total: number;
};

export const checkoutResponseSchema = z.object({
  order_number: z.string(),
  status: z.string(),
  payment_status: z.string(),
  payment_method: z.string(),
  subtotal: z.number().int(),
  discount: z.number().int(),
  tax: z.number().int(),
  shipping_total: z.number().int(),
  grand_total: z.number().int(),
  cod_surcharge: z.number().int(),
  amount_due: z.number().int(),
  currency: currencySchema,
  // Data-driven payment instructions (e.g. bank account details); the client labels them (Rule 4).
  payment_instructions: z.record(z.string(), z.string()),
});

export type CheckoutResponse = z.infer<typeof checkoutResponseSchema>;

// The §4 409 body: the freshly recomputed breakdown the customer must re-confirm. Mirrors
// schemas.pricing.PriceBreakdown.
export const priceBreakdownSchema = z.object({
  lines: z.array(
    z.object({
      variant_id: z.number().int(),
      product_id: z.number().int(),
      quantity: z.number().int(),
      unit_price: z.number().int(),
      line_total: z.number().int(),
      components: z.array(priceComponentSchema),
    }),
  ),
  subtotal: z.number().int(),
  discount: z.number().int(),
  coupon_code: z.string().nullable(),
  tax: z.number().int(),
  shipping: z.number().int(),
  grand_total: z.number().int(),
  currency: currencySchema,
});

export type PriceBreakdown = z.infer<typeof priceBreakdownSchema>;

const priceChangedDetailSchema = z.object({
  code: z.literal("checkout.price_changed"),
  breakdown: priceBreakdownSchema,
  grand_total: z.number().int(),
});

// Thrown when the server re-prices to a different total (§4). Carries the fresh breakdown so the UI
// can show the customer the new price and require an explicit re-confirm before re-submitting.
export class PriceChangedError extends Error {
  constructor(
    readonly breakdown: PriceBreakdown,
    readonly grandTotal: number,
  ) {
    super("checkout.price_changed");
    this.name = "PriceChangedError";
  }
}

// Place the order. A bespoke fetch (not the generic apiFetch) because the 409 body carries the
// fresh breakdown, which the code-only ApiError would drop — on that one status we parse it into a
// typed PriceChangedError. Every other non-2xx throws ApiError so callers localize the code (§12).
export async function placeOrder(
  request: CheckoutRequest,
  csrfToken: string,
): Promise<CheckoutResponse> {
  const response = await fetch(`${API_BASE_URL}/checkout`, {
    method: "POST",
    credentials: "include",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      [CSRF_HEADER]: csrfToken,
    },
    body: JSON.stringify(request),
  });

  const body = await response.json().catch(() => null);

  if (response.ok) {
    return checkoutResponseSchema.parse(body);
  }

  const detail = (body as { detail?: unknown } | null)?.detail;
  const priceChanged = priceChangedDetailSchema.safeParse(detail);
  if (response.status === 409 && priceChanged.success) {
    throw new PriceChangedError(priceChanged.data.breakdown, priceChanged.data.grand_total);
  }

  // The `X-Request-ID` header goes on this one too: checkout is the failure a customer is most
  // likely to phone about, and it is the one call that does not go through `apiFetch` (phase-7 T19).
  throw new ApiError(response.status, extractCode(body), null, response.headers.get("X-Request-ID"));
}
