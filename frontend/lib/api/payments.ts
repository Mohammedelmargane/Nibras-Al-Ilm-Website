import { z } from "zod";

import { apiFetch, queryString } from "./client";
import type { Locale } from "../../i18n/routing";

// Payment methods offered at checkout (§10). `card` exists as a backend stub but is not offered in
// the UI — selecting it would 422 (checkout.card_unavailable); a real gateway is a later phase.
export const PAYMENT_METHODS = ["bank_transfer", "cash_on_delivery", "cash_on_pickup"] as const;
export type PaymentMethod = (typeof PAYMENT_METHODS)[number];

// The stored bank-transfer receipt (backend ReceiptUploadResponse): a URL only, never base64
// (§13.3). The order stays awaiting_verification until an admin confirms the transfer (§10).
export const receiptUploadSchema = z.object({
  receipt_url: z.string(),
  payment_status: z.string(),
});

export type ReceiptUpload = z.infer<typeof receiptUploadSchema>;

// Upload a bank-transfer proof of payment as multipart (no base64, §13.3). Gated server-side by the
// order number + the checkout phone (§13.8) — no CSRF (the orders router is capability-gated, not
// cookie-authorised). The browser sets the multipart Content-Type/boundary, so we don't.
export function uploadReceipt(
  orderNumber: string,
  phone: string,
  file: File,
  locale: Locale,
): Promise<ReceiptUpload> {
  const form = new FormData();
  form.append("file", file);
  form.append("phone", phone);
  return apiFetch(
    `/orders/${encodeURIComponent(orderNumber)}/receipt${queryString({ locale })}`,
    receiptUploadSchema,
    { method: "POST", body: form },
  );
}
