import { z } from "zod";

import { apiFetch } from "./client";
import { currencySchema, priceComponentSchema } from "./cart";
import type { PrintMethod } from "./configurator";

// The live configured-stole quote (SPEC §4 / §5.1). `POST /pricing/quote` is the frontend's single
// source of prices (Rule 2) — the client holds no formula. It is unauthenticated and side-effect-
// free (no CSRF; IP rate-limited server-side), so this is a plain POST.
//
// The response mirrors backend `schemas.pricing.PriceBreakdown`, but a **design** line differs from
// the checkout mirror in `checkout.ts`: `variant_id`/`product_id` come back `null` and
// `stole_base_id`/`method` carry the identity instead (the T5 `QuoteLineOut`). So this file models
// the design-aware line rather than reusing the variant-only `priceBreakdownSchema`.

export const quoteLineSchema = z.object({
  item_type: z.string(),
  quantity: z.number().int(),
  unit_price: z.number().int(),
  line_total: z.number().int(),
  // The itemised "why" (§4): base + method_surcharge + press_pass for a design line.
  components: z.array(priceComponentSchema),
  variant_id: z.number().int().nullable().optional(),
  product_id: z.number().int().nullable().optional(),
  stole_base_id: z.number().int().nullable().optional(),
  method: z.string().nullable().optional(),
});

export const designQuoteSchema = z.object({
  lines: z.array(quoteLineSchema),
  subtotal: z.number().int(),
  discount: z.number().int(),
  coupon_code: z.string().nullable(),
  tax: z.number().int(),
  shipping: z.number().int(),
  grand_total: z.number().int(),
  currency: currencySchema,
});

export type QuoteLine = z.infer<typeof quoteLineSchema>;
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
