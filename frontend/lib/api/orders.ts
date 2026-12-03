import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { currencySchema, priceComponentSchema } from "./cart";
import { checkedAtSizeSchema, preflightFindingSchema } from "./uploads";
import type { Locale } from "../../i18n/routing";

// Zod schemas mirroring the T9 order-tracking contract (backend/app/schemas/order.py). The tracked
// order is a read surface: every money field is integer minor units (dirham), a **frozen**
// PricingService result read off the order — never recomputed here (Rule 2, §13.2). The backend
// resolves product names + currency per locale and deliberately omits the stored phone/email
// (§13.7); the client sends no price of its own.

// One graduate on a §7 class line. `unit_index` is 1-based — the same number the production ZIP
// pads into `order/NB-2026-0417/{index}_{name}/`, so the customer's list and the press operator's
// folders are numbered alike. **No canvas here, by contract** (backend `OrderPersonalizationOut`):
// sixty substituted canvases in a tracking response is §13.3's "several megabytes" mistake, and a
// customer tracking an order wants the names.
export const orderUnitSchema = z.object({
  unit_index: z.number().int(),
  field_values: z.record(z.string(), z.string()),
});

// §7's roster as the **order** holds it — the frozen snapshot checkout wrote, never the live
// roster (Rule 3). Editing the class list after the order was placed does not change this.
export const orderPersonalizationSchema = z.object({
  fields: z.array(z.string()),
  unit_count: z.number().int(),
  units: z.array(orderUnitSchema),
});

// The §9 file an upload line prints, as the customer's own tracking page shows it (phase-7 T5).
// Read entirely off the **frozen** `OrderItem.artwork_snapshot` (Rule 3, D10): the asset row can be
// re-preflighted, or judged against a threshold the shop moves next month, and a page that
// dereferenced it would show verdicts that are not the ones this order was accepted under.
//
// **No URL and no storage key, by contract.** An artwork object lives under the non-public
// `artwork/` prefix (§13.5); the customer already has their own file, and a link they cannot follow
// is worse than none. Signed, expiring URLs are T9/T10's subject.
export const orderArtworkSchema = z.object({
  filename: z.string(),
  // Every finding, `ok` and `not_checked` included — a list that kept only the warnings would read
  // as a clean bill of health for what could not be inspected.
  findings: z.array(preflightFindingSchema),
  // Which of them the customer accepted, and when (§9's "record the customer's acknowledgement").
  acknowledged: z.array(z.string()),
  acknowledged_at: z.string().nullable(),
  ordered_size: checkedAtSizeSchema.nullable(),
});

export const orderItemSchema = z.object({
  product_name: z.string(),
  product_slug: z.string(),
  variant_sku: z.string().nullable(),
  variant_attributes: z.record(z.string(), z.unknown()),
  quantity: z.number().int(),
  unit_price: z.number().int(),
  line_total: z.number().int(),
  components: z.array(priceComponentSchema),
  // Set on a §7 class line, null on every other kind. On a class line `quantity` and
  // `personalization.unit_count` are two names for the same number (phase-6 Q5).
  personalization: orderPersonalizationSchema.nullable(),
  // Set on an §9 upload line, null on every other kind. The two never appear together: a class
  // order prints designs the customer configured, an upload order prints a file they sent.
  artwork: orderArtworkSchema.nullable(),
});

// One entry in the §8 status timeline. `actor` is carried by the API but is not surfaced to the
// customer (it can be an admin uuid — §13.7); the UI shows the transition, timestamp, and note.
export const orderEventSchema = z.object({
  from_status: z.string().nullable(),
  to_status: z.string(),
  actor: z.string(),
  note: z.string().nullable(),
  created_at: z.string(),
});

export const orderDetailSchema = z.object({
  order_number: z.string(),
  status: z.string(),
  payment_status: z.string(),
  payment_method: z.string(),
  customer_name: z.string(),
  language: z.string(),
  shipping_method: z.string().nullable(),
  // Frozen delivery snapshot (null for pickup); the customer's own data, authorized access only.
  shipping_address: z.record(z.string(), z.unknown()).nullable(),
  waybill_number: z.string().nullable(),
  subtotal: z.number().int(),
  discount: z.number().int(),
  tax: z.number().int(),
  shipping_total: z.number().int(),
  grand_total: z.number().int(),
  currency: currencySchema,
  created_at: z.string(),
  items: z.array(orderItemSchema),
  events: z.array(orderEventSchema),
});

export type OrderUnit = z.infer<typeof orderUnitSchema>;
export type OrderPersonalization = z.infer<typeof orderPersonalizationSchema>;
export type OrderArtwork = z.infer<typeof orderArtworkSchema>;
export type OrderItem = z.infer<typeof orderItemSchema>;
export type OrderEvent = z.infer<typeof orderEventSchema>;
export type OrderDetail = z.infer<typeof orderDetailSchema>;

// Guest order lookup (§13.8): order number **plus** the phone used at checkout — never the number
// alone. Requires a session (the storefront guest session), but no CSRF: the orders router is
// capability-gated (order# + phone), not cookie-authorised, like payments.ts `uploadReceipt`. A
// wrong phone / unknown number returns the same generic 404 `orders.not_found` (no enumeration).
export function lookupOrder(
  orderNumber: string,
  phone: string,
  locale: Locale,
): Promise<OrderDetail> {
  return apiFetch(`/orders/lookup${queryString({ locale })}`, orderDetailSchema, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ order_number: orderNumber, phone }),
  });
}
