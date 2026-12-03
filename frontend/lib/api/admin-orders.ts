import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { CSRF_HEADER } from "./auth";
import { downloadBinary, objectUrlFor } from "./binary";
import { currencySchema } from "./cart";
import { orderArtworkSchema, orderEventSchema, orderItemSchema } from "./orders";
import type { Locale } from "../../i18n/routing";

// Zod mirrors of the T10 admin order contract (backend/app/schemas/admin_order.py). The staff
// surface carries MORE than the §13.7-redacted customer view: the full customer contact and the
// T6 Payment sidecar (amount, receipt URL, verifier). Every money field is integer minor units
// (dirham) — a **frozen** PricingService result read off the order, never recomputed here (Rule 2).
// Items/events reuse the T9 mirrors; currency the cart mirror.

// Structural enum mirrors (like admin.ts productTypeSchema) — the fixed §8/§10 domains the API
// validates. NOT business data: Rule 4 governs colours/methods/prices, not lifecycle enums. Used
// only to populate the queue filters + the transition dropdown; labels come from message files.
export const ORDER_STATUSES = [
  "draft",
  "awaiting_payment",
  "payment_confirmed",
  "proof_sent",
  "proof_approved",
  "in_production",
  "quality_check",
  "ready_for_pickup",
  "shipped",
  "completed",
  "cancelled",
  "refunded",
] as const;

export const PAYMENT_METHOD_FILTERS = [
  "bank_transfer",
  "cash_on_delivery",
  "cash_on_pickup",
  "card",
] as const;

// The §5.1 print methods, for §11's "filterable by method (so the vinyl operator sees only vinyl
// jobs)". Structural like the two above: the two spec'd methods behave differently in the renderer
// and the validator, so they are a domain the API validates (`PrintMethod`), not shop data. Rule 4
// governs colours/fonts/prices/caps — those come from rows and none of them appear here. Labels are
// the existing `Configurator.method.*` message keys, not duplicated.
export const PRINT_METHOD_FILTERS = ["sublimation", "vinyl"] as const;

export type OrderStatusValue = (typeof ORDER_STATUSES)[number];

export const adminOrderListItemSchema = z.object({
  order_number: z.string(),
  status: z.string(),
  payment_status: z.string(),
  payment_method: z.string(),
  customer_name: z.string(),
  grand_total: z.number().int(),
  created_at: z.string(),
  // The print methods this order must be MANUFACTURED in, read off each configured line's frozen
  // design snapshot — empty for a standard catalogue order. Not to be confused with
  // `payment_method` above.
  print_methods: z.array(z.string()),
  // §4's rush request, frozen at checkout — the customer was told it moves the order up the queue.
  is_rush: z.boolean(),
  // Whether the shop still owes this order artwork (T44). True while a guided order's generated
  // draft has had no correction saved against it. Server-derived, like `allowed_transitions`: the
  // rule is business logic and a second copy of it here is a copy that drifts.
  needs_design: z.boolean(),
});

export const adminOrderQueueSchema = z.object({
  orders: z.array(adminOrderListItemSchema),
  // Counts across the method-filtered set (independent of the status filter) — the full status
  // breakdown alongside a narrowed list.
  counts_by_status: z.record(z.string(), z.number().int()),
  currency: currencySchema,
});

// The T6 Payment sidecar as the admin sees it — receipt_url is a URL only, never base64 (§13.3).
export const adminPaymentSchema = z.object({
  method: z.string(),
  status: z.string(),
  amount: z.number().int(),
  receipt_url: z.string().nullable(),
  provider_reference: z.string().nullable(),
  verified_by: z.string().nullable(),
  verified_at: z.string().nullable(),
});

// §11's personalisation table (phase-6 T15). The customer's unit row plus `folder` — §7 item 6's
// `{index}_{name}` directory this graduate's artefacts are filed under, composed server-side by the
// same helpers the renderer names folders with. Staff are the audience that has to match a table
// row against a directory in the ZIP; the §13.7 customer view carries the names without it.
export const adminUnitSchema = z.object({
  unit_index: z.number().int(),
  folder: z.string(),
  field_values: z.record(z.string(), z.string()),
});

export const adminPersonalizationSchema = z.object({
  // The master's own field keys, in canvas order — the table's columns come from here, so no
  // field name is written down in the UI (Rule 4).
  fields: z.array(z.string()),
  unit_count: z.number().int(),
  units: z.array(adminUnitSchema),
});

// §9's artwork block as the **shop** reads it (phase-7 T7): the customer's own block plus the
// handle staff open the file with and the three things a press operator needs that a customer does
// not. `.extend` for the same reason as the line below — a field added to the shared §9 contract
// reaches this one too.
//
// **Nothing here is withheld from `production_staff`.** Staff have to open the customer's file to
// print it, which is the whole job; D7's redaction is about contact details no shop-floor task
// uses, and this is the opposite case.
//
// Still no URL and no storage key: an artwork object and its preview both live under the
// non-public `artwork/` prefix (§13.5), and the two `/artwork/…` routes below read them back
// through the staff role check. An id and no address, exactly like a production file.
export const adminOrderArtworkSchema = orderArtworkSchema.extend({
  // Null only for a snapshot written before the id was recorded; without it there is no download.
  asset_id: z.string().nullable(),
  // The sniffed format's human name — an `.ai` is a PDF carrying its own name, and an operator
  // about to open it must be told which of the two they are getting.
  label: z.string(),
  size_bytes: z.number().int(),
  // **The one field on this block that is not frozen.** Everything else describes what the order
  // was accepted under (Rule 3); this answers "may I open it now", so it is read off the live
  // `UploadedAsset` row. Null means the order names a row the table no longer has — which
  // `artworkDownloadState` treats as a refusal, not as a missing opinion.
  virus_scan_status: z.string().nullable(),
  // Whether §9's raster preview exists, as a boolean and never as its address. False for the
  // formats T3 has no rasteriser for (a PDF, an EPS).
  preview_available: z.boolean(),
});

// What the customer asked for on one side of the stole, and what they asked for overall (T43's
// brief, read by staff at T44).
//
// The **frozen** brief, like the canvas beside it: the customer's own `Design` row stays theirs to
// edit after checkout, and this has to keep saying what was ordered (Rule 3). It sits beside the
// artwork rather than instead of it, because staff adjust the design — so *what was asked for* and
// *what the design now says* are two questions and only one is answerable from the canvas.
export const adminOrderBriefSideSchema = z.object({
  panel_index: z.number().int(),
  // The panel's place on the garment (LEFT/RIGHT/BACK/BAND), from the frozen panel list. Labelled
  // through `GuidedOrder.panelRole` — the same words the customer answered under.
  role: z.string().nullable(),
  text: z.string(),
  font_family: z.string(),
  fill: z.string(),
  // This side carries the graduate's name, filled in per stole from the §7 class list.
  personalise: z.boolean(),
});

export const adminOrderBriefSchema = z.object({
  sides: z.array(adminOrderBriefSideSchema),
  // Anything the customer wanted the designer to know, in their own words.
  note: z.string().nullable(),
});

// The editable artwork on a configured line (T37) — what the correction editor opens.
//
// The **frozen** `design_json["canvas_json"]`, not the live `Design` row: the customer may have
// gone on editing the design they saved, and what this order prints is what it froze at checkout
// (Rule 3). `stole_base_id` and `method` are here so the editor can lock them — a correction may
// change the artwork and nothing else.
export const adminOrderDesignSchema = z.object({
  item_id: z.string(),
  stole_base_id: z.number().int(),
  method: z.string(),
  // Rule 1: a re-editing record, never a print file. The server renders production artefacts.
  canvas_json: z.record(z.string(), z.unknown()),
  // How many times this line has already been corrected, so the screen can say so rather than
  // implying the artwork on it is the original.
  revision_count: z.number().int(),
  // When the latest correction was saved, null if there has been none (T39). Compared with the
  // rejection and with `proof_sent_at` in `lib/admin/proof-correction`.
  last_corrected_at: z.string().nullable(),
  // The customer's answers, on a line that came from the guided steps (T44); null on a design drawn
  // in the editor, where the canvas *is* what the customer asked for.
  brief: adminOrderBriefSchema.nullable(),
});

// The customer's frozen line, with the roster and the artwork widened for staff. `.extend` rather
// than a second object literal, so a field added to the shared order contract reaches this one too.
export const adminOrderItemSchema = orderItemSchema.extend({
  personalization: adminPersonalizationSchema.nullable(),
  artwork: adminOrderArtworkSchema.nullable(),
  design: adminOrderDesignSchema.nullable(),
});

export const adminOrderDetailSchema = z.object({
  order_number: z.string(),
  status: z.string(),
  payment_status: z.string(),
  payment_method: z.string(),
  // Contact details the §13.7 customer view redacts — staff are authorized to see them, with one
  // exception: `customer_email` is **admin-only** (Phase-7 D7), so it arrives null for
  // `production_staff` whatever the order carries. Already nullable because a guest need not give
  // one, which is why the redaction needed no wire change — but a null here now means either
  // "none on file" or "not an admin", and nothing downstream should read it as the former.
  customer_name: z.string(),
  customer_email: z.string().nullable(),
  customer_phone: z.string(),
  // The optional second number from checkout (T42) — a backup contact, not redacted from staff.
  customer_phone_alt: z.string().nullable(),
  language: z.string(),
  shipping_method: z.string().nullable(),
  shipping_address: z.record(z.string(), z.unknown()).nullable(),
  waybill_number: z.string().nullable(),
  // Whether the customer asked for rush turnaround (§4), frozen at checkout.
  is_rush: z.boolean(),
  // Frozen totals — the PricingService output at checkout, read not recomputed (Rule 2).
  subtotal: z.number().int(),
  discount: z.number().int(),
  tax: z.number().int(),
  shipping_total: z.number().int(),
  grand_total: z.number().int(),
  currency: currencySchema,
  payment: adminPaymentSchema.nullable(),
  // --- Composition + the §8 proof gate (T12) --------------------------------
  // Whether the order carries a configured-design line, i.e. whether there is anything to
  // manufacture (§6). Served, not derived: `items` carries the frozen product identity, not the
  // design FK, so the client genuinely cannot tell a configured stole from a catalogue line.
  is_configured: z.boolean(),
  proof_sent_at: z.string().nullable(),
  // Set **only** by the customer's tokenised approval — staff read it, never write it (§8).
  proof_approved_at: z.string().nullable(),
  // The tokenised approval link while a token exists, so the shop can send it through its own
  // channel (§10's WhatsApp delivery is still a stub). Null before the first send and after a
  // rejection, which clears the token.
  proof_url: z.string().nullable(),
  // The legal next statuses from the current state, computed by the server's own §8 graph. The
  // transition dropdown renders exactly these rather than the full ORDER_STATUSES domain, so the
  // UI cannot offer an edge the server would reject — and there is no second copy of the graph
  // here to drift from the one that is enforced (Rule 4).
  allowed_transitions: z.array(z.string()),
  // Whether staff may still correct the artwork on this order (T37). False once the §8 gate has
  // opened — past `proof_approved` the customer has approved a specific document and material may
  // be committed. Server-derived for the same reason `allowed_transitions` is: there is no second
  // copy of the rule here to drift from the one that is enforced.
  design_editable: z.boolean(),
  // Whether the shop still owes this order artwork (T44) — the queue badge's own field, served here
  // too so the detail says the same thing the row did.
  needs_design: z.boolean(),
  created_at: z.string(),
  items: z.array(adminOrderItemSchema),
  events: z.array(orderEventSchema),
});

export type AdminOrderListItem = z.infer<typeof adminOrderListItemSchema>;
export type AdminOrderQueue = z.infer<typeof adminOrderQueueSchema>;
export type AdminPayment = z.infer<typeof adminPaymentSchema>;
export type AdminUnit = z.infer<typeof adminUnitSchema>;
export type AdminPersonalization = z.infer<typeof adminPersonalizationSchema>;
export type AdminOrderArtwork = z.infer<typeof adminOrderArtworkSchema>;
export type AdminOrderBriefSide = z.infer<typeof adminOrderBriefSideSchema>;
export type AdminOrderBrief = z.infer<typeof adminOrderBriefSchema>;
export type AdminOrderDesign = z.infer<typeof adminOrderDesignSchema>;
export type AdminOrderItem = z.infer<typeof adminOrderItemSchema>;
export type AdminOrderDetail = z.infer<typeof adminOrderDetailSchema>;

export type AdminOrderFilters = {
  status?: string;
  paymentMethod?: string;
  printMethod?: string;
  // §11's production-day view: an ISO `YYYY-MM-DD` calendar day, resolved server-side in the shop's
  // own timezone (`reports.timezone`). The day an order went **onto the bench** — its
  // `in_production` transition — not the day it was ordered.
  productionDay?: string;
  // The designer's worklist (T44): only the orders still waiting on the shop to finish artwork it
  // generated from a customer's answers. Undefined is "don't care"; `false` is the everything-else
  // queue rather than a synonym for unfiltered.
  needsDesign?: boolean;
};

// JSON mutation with the CSRF token replayed in the configured header (§13.7), mirroring admin.ts.
function jsonInit(method: string, csrfToken: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify(body),
  };
}

export function listAdminOrders(filters: AdminOrderFilters = {}): Promise<AdminOrderQueue> {
  const query = queryString({
    status: filters.status,
    payment_method: filters.paymentMethod,
    print_method: filters.printMethod,
    production_day: filters.productionDay,
    needs_design: filters.needsDesign === undefined ? undefined : String(filters.needsDesign),
  });
  return apiFetch(`/admin/orders${query}`, adminOrderQueueSchema);
}

export function getAdminOrder(orderNumber: string, locale: Locale): Promise<AdminOrderDetail> {
  return apiFetch(
    `/admin/orders/${encodeURIComponent(orderNumber)}${queryString({ locale })}`,
    adminOrderDetailSchema,
  );
}

// Mark a bank-transfer payment verified (§10) → payment_confirmed. The reference is optional; the
// backend guards that the order is a bank transfer in awaiting_verification (else 409).
export function verifyPayment(
  orderNumber: string,
  reference: string | null,
  locale: Locale,
  csrfToken: string,
): Promise<AdminOrderDetail> {
  return apiFetch(
    `/admin/orders/${encodeURIComponent(orderNumber)}/verify-payment${queryString({ locale })}`,
    adminOrderDetailSchema,
    jsonInit("POST", csrfToken, { reference }),
  );
}

// Drive a §8 status transition. The note is mandatory on cancellation (§11) — the server is the
// authority (422), the UI gates it for UX. An illegal edge → 409 admin_orders.illegal_transition.
// `waybillNumber` is §10's courier number and rides the transition because the shipped
// notification is sent from that same call — recording it afterwards would send the message
// without it. The server accepts it only on the `shipped` edge and answers
// `admin_orders.waybill_not_shippable` anywhere else rather than dropping it.
export function transitionOrder(
  orderNumber: string,
  toStatus: string,
  note: string | null,
  waybillNumber: string | null,
  locale: Locale,
  csrfToken: string,
): Promise<AdminOrderDetail> {
  return apiFetch(
    `/admin/orders/${encodeURIComponent(orderNumber)}/transition${queryString({ locale })}`,
    adminOrderDetailSchema,
    jsonInit("POST", csrfToken, {
      to_status: toStatus,
      note,
      waybill_number: waybillNumber,
    }),
  );
}


// §10 click-to-send WhatsApp (T35). The platform's own WhatsApp delivery is a stub, so every
// notification it composes reaches nobody; this is the version that needs no provider — the shop
// opens a `wa.me` link with the message already written and presses send.
//
// It reports no delivery, and the UI must not imply otherwise: we hand a message to a person and
// never learn whether they sent it. `wa_url` is null when the customer's phone yields no usable
// digits, and then the body is shown to be copied by hand rather than linked to an empty chat.
export const outgoingMessageSchema = z.object({
  // The template registry key — the label comes from message files, so no copy lives here (Rule 5).
  template: z.string(),
  // Rendered in the customer's own language by the backend registry: what the shop sends is what
  // the platform would have sent.
  body: z.string(),
  wa_url: z.string().nullable(),
});

export const outgoingMessagesSchema = z.object({
  messages: z.array(outgoingMessageSchema),
});

export type OutgoingMessage = z.infer<typeof outgoingMessageSchema>;

export function listOutgoingMessages(orderNumber: string) {
  return apiFetch(
    `/admin/orders/${encodeURIComponent(orderNumber)}/messages`,
    outgoingMessagesSchema,
  );
}

// Record that the cash for a §10 cash order has arrived (T33).
//
// A *payment* action, not a status one: by the time the money lands the order is already shipped or
// waiting at the counter, so this moves `payment_status` and leaves the §8 lifecycle alone. No body
// — unlike a bank transfer there is no reference to check; the fact recorded is that someone handed
// over cash.
export function recordCashPayment(
  orderNumber: string,
  locale: Locale,
  csrfToken: string,
): Promise<AdminOrderDetail> {
  return apiFetch(
    `/admin/orders/${encodeURIComponent(orderNumber)}/cash-payment${queryString({ locale })}`,
    adminOrderDetailSchema,
    { method: "POST", headers: { [CSRF_HEADER]: csrfToken } },
  );
}

// Record an approval the customer gave out of band — WhatsApp, phone, at the counter (T32).
//
// The customer's own tokenised click stays the better approval and the preferred route: it is the
// only one that is unforgeable, which is what §8's gate is for. This is the fallback for a customer
// who will not click a link, and `note` is mandatory because it is the attestation — the §8 audit
// log records the staff member's id and *how* the customer approved, so the two paths stay told
// apart permanently.
export function recordProofApproval(
  orderNumber: string,
  note: string,
  locale: Locale,
  csrfToken: string,
): Promise<AdminOrderDetail> {
  return apiFetch(
    `/admin/orders/${encodeURIComponent(orderNumber)}/proof-approval${queryString({ locale })}`,
    adminOrderDetailSchema,
    jsonInit("POST", csrfToken, { note }),
  );
}

// The response to a correction: the order as it now stands, plus what the correction would have
// cost if the order were being sold today.
export const designCorrectionSchema = z.object({
  order: adminOrderDetailSchema,
  // What §4's three artwork-sensitive terms — printed area, vinyl press passes, font licensing —
  // would add up to now, minus what they were frozen at. **Reported, never charged:** the order
  // keeps the price it was sold at. Positive means the shop is absorbing a larger job than it sold.
  price_delta: z.number().int(),
  // Whether this correction killed a proof link that was live, so the customer can no longer
  // approve the superseded document.
  invalidated_proof: z.boolean(),
});

export type DesignCorrection = z.infer<typeof designCorrectionSchema>;

// Correct the artwork on a placed order after the customer rejected the proof (T37).
//
// **Why this route exists at all.** Rejecting a proof returns the order to a pre-proof state whose
// only offered action is "send the proof again" — and the proof renders from the frozen
// `design_json`, which nothing could write after checkout. So the re-send was byte-identical to the
// proof just rejected, and the shop could loop forever. This is what makes a re-send mean something.
//
// Only the artwork moves. The stole, the method, the panel geometry, the roster, the quantity and
// the price are what was sold; `note` is mandatory because this edits the render source of an order
// the customer has already paid for.
export function correctOrderDesign(
  orderNumber: string,
  body: { item_id: string; canvas_json: Record<string, unknown>; note: string },
  locale: Locale,
  csrfToken: string,
): Promise<DesignCorrection> {
  return apiFetch(
    `/admin/orders/${encodeURIComponent(orderNumber)}/design-correction${queryString({ locale })}`,
    designCorrectionSchema,
    jsonInit("POST", csrfToken, body),
  );
}

// --- §9 artwork (phase-7 T7) ------------------------------------------------

function artworkPath(orderNumber: string, assetId: string): string {
  return `/admin/orders/${encodeURIComponent(orderNumber)}/artwork/${encodeURIComponent(assetId)}`;
}

// Download the customer's own print file — the artefact an upload order exists to produce.
// **Gated server-side on the §9 virus scan**: `pending` and `infected` both come back 409 with
// `virusscan.pending` / `virusscan.infected`, which `AdminOrders.errors` already words from T4.
// The panel disables the button on the same condition, but the server is the authority (Rule 3).
export function downloadOrderArtwork(orderNumber: string, assetId: string): Promise<void> {
  return downloadBinary(artworkPath(orderNumber, assetId), `${orderNumber}-artwork`);
}

// An object URL for §9's raster preview — *"a preview thumbnail for the admin view"*. **Not gated
// on the scan** (D18): it is a PNG the server rendered, never the customer's bytes, so the panel
// can show what arrived while the scan is still running and after an infected file is quarantined.
// The caller must `URL.revokeObjectURL` it when the preview goes away.
export function orderArtworkPreviewObjectUrl(
  orderNumber: string,
  assetId: string,
): Promise<string> {
  return objectUrlFor(`${artworkPath(orderNumber, assetId)}/preview`);
}
