import { z } from "zod";

import { apiFetch } from "./client";
import { currencySchema, priceComponentSchema } from "./cart";
import type { PrintMethod } from "./configurator";

// The live configured-stole quote (SPEC §4 / §5.1). `POST /pricing/quote` is the frontend's single
// source of prices (Rule 2) — the client holds no formula. It is unauthenticated and side-effect-
// free (no CSRF; IP rate-limited server-side), so this is a plain POST.
//
// The response mirrors backend `schemas.pricing.PriceBreakdown`, and this file is where that mirror
// lives — `checkout.ts` imports it for the §4 409 body rather than keeping a second copy. It kept
// one until phase-7 T20, and the copy was **wrong in the way that matters**: it modelled a variant
// line only, so `variant_id`/`product_id` were non-nullable and `item_type`/`stole_base_id`/`method`
// were missing. A configured-stole line sends nulls there, so a price change during a stole
// checkout failed to parse and the customer got a generic error instead of §4's re-confirm.

export const quoteLineSchema = z.object({
  item_type: z.string(),
  quantity: z.number().int(),
  unit_price: z.number().int(),
  line_total: z.number().int(),
  // The itemised "why" (§4): base + method_surcharge + press_pass for a design line. These are
  // **per unit** and sum to `unit_price`.
  components: z.array(priceComponentSchema),
  // §4's one-off charges — `setup_fee`, and `rush_fee` when the cart asked for rush — which sit
  // outside the unit price: `line_total === unit_price * quantity + sum(line_components)`. Kept a
  // separate list rather than merged into `components` because merging would charge a per-order fee
  // once per stole. Empty on a variant line, which has neither.
  line_components: z.array(priceComponentSchema),
  variant_id: z.number().int().nullable().optional(),
  product_id: z.number().int().nullable().optional(),
  stole_base_id: z.number().int().nullable().optional(),
  method: z.string().nullable().optional(),
});

// `schemas.pricing.PriceBreakdown` — the whole quote. `designQuoteSchema` below is this same shape
// under the name the configurator's live quote reads it by.
export const priceBreakdownSchema = z.object({
  lines: z.array(quoteLineSchema),
  subtotal: z.number().int(),
  discount: z.number().int(),
  coupon_code: z.string().nullable(),
  tax: z.number().int(),
  shipping: z.number().int(),
  grand_total: z.number().int(),
  currency: currencySchema,
});

export const designQuoteSchema = priceBreakdownSchema;

export type QuoteLine = z.infer<typeof quoteLineSchema>;
export type PriceBreakdown = z.infer<typeof priceBreakdownSchema>;
export type DesignQuote = z.infer<typeof designQuoteSchema>;

export type DesignQuoteInput = {
  stoleBaseId: number;
  method: PrintMethod;
  quantity: number;
  // `canvas.toJSON()` — the T5 validator re-checks and prices it server-side (Rule 3). Empty until
  // the text tool (T10) adds objects; an empty design prices as base + method_surcharge.
  canvasJson: unknown;
  couponCode?: string;
};

// Quote a single live, unsaved configured stole. A 422 carries a `design.*` code (an invalid design,
// e.g. `design.method_not_allowed`) and 429 `pricing.rate_limited` — both surfaced by `apiFetch`.
export function quoteConfiguredDesign(input: DesignQuoteInput): Promise<DesignQuote> {
  const body = {
    lines: [
      {
        item_type: "design",
        quantity: input.quantity,
        stole_base_id: input.stoleBaseId,
        method: input.method,
        canvas_json: input.canvasJson ?? {},
      },
    ],
    coupon_code: input.couponCode ?? null,
  };
  return apiFetch("/pricing/quote", designQuoteSchema, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}
