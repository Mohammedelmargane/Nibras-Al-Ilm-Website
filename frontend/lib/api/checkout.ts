import { z } from "zod";

import { API_BASE_URL, ApiError, extractCode } from "./client";
import { CSRF_HEADER } from "./auth";
import { currencySchema } from "./cart";
import type { PaymentMethod } from "./payments";
// The §4 409 body carries `schemas.pricing.PriceBreakdown`, which `pricing.ts` already mirrors.
// Imported rather than re-declared: this file kept its own copy until phase-7 T20, and the copy
// modelled a *variant* line only — so a price change during a configured-stole checkout failed
// to parse and the customer saw a generic error where §4 requires a re-confirm.
import { priceBreakdownSchema, type PriceBreakdown } from "./pricing";

// Zod schemas mirroring the T8 checkout contract (backend/app/schemas/checkout.py). The request
// carries the customer identity (incl. the phone stored for §13.8 guest lookup), the delivery
// address (omitted for in-store pickup), the chosen shipping rate, the payment method, and the client's **displayed** grand
// total. That total is a display hint only (Rule 2, §13.2): the server re-prices from scratch and
// returns 409 with a fresh breakdown if it disagrees (§4). Money is integer minor units (dirham).

export type CheckoutAddress = {
  recipient_name: string;
  phone: string;
  line1: string;
  line2?: string;
  city: string;
  // Optional since the city is chosen from the shop's delivery list (T42).
  region?: string;
  notes?: string;
};

export type CheckoutRequest = {
  customer_name: string;
  customer_email?: string;
  // Digits only (`lib/checkout/phone`); the server refuses anything else.
  customer_phone: string;
  // An optional second number for staff and the courier; never a tracking credential.
  customer_phone_alt?: string;
  language: "ar" | "en";
  // Required with a delivery rate (`checkout.address_required`); a pickup sends none.
  shipping_address?: CheckoutAddress;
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
  // What the customer pays — the grand total; no payment method adds to it.
  amount_due: z.number().int(),
  currency: currencySchema,
  // Data-driven payment instructions (e.g. bank account details); the client labels them (Rule 4).
  payment_instructions: z.record(z.string(), z.string()),
});

export type CheckoutResponse = z.infer<typeof checkoutResponseSchema>;

// Kept exported here because the checkout UI reaches for it through this module.
export { priceBreakdownSchema };
export type { PriceBreakdown };

// The §4 409 body **as it reaches the wire**, envelope and all: FastAPI puts an `HTTPException`
// detail under `detail`, so that wrapper is part of the contract rather than something to strip
// before checking. Mirrors `schemas.checkout.PriceChangedEnvelope` (phase-7 T20 made the backend
// declare it; before that this was the one response shape the OpenAPI schema did not carry).
export const priceChangedEnvelopeSchema = z.object({
  detail: z.object({
    code: z.literal("checkout.price_changed"),
    breakdown: priceBreakdownSchema,
    grand_total: z.number().int(),
  }),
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
    // contract: POST /checkout 201
    return checkoutResponseSchema.parse(body);
  }

  // contract: POST /checkout 409
  const priceChanged = priceChangedEnvelopeSchema.safeParse(body);
  if (response.status === 409 && priceChanged.success) {
    const { breakdown, grand_total: grandTotal } = priceChanged.data.detail;
    throw new PriceChangedError(breakdown, grandTotal);
  }

  // The `X-Request-ID` header goes on this one too: checkout is the failure a customer is most
  // likely to phone about, and it is the one call that does not go through `apiFetch` (phase-7 T19).
  throw new ApiError(response.status, extractCode(body), null, response.headers.get("X-Request-ID"));
}
