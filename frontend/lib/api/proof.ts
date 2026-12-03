import { z } from "zod";

import { apiFetch } from "./client";

// Zod mirror of the T11 proof contract (backend/app/schemas/proof.py) — the §8 approval gate:
// "Proof approval happens via a tokenised link requiring no login."
//
// **These are the only mutating calls in this codebase that send no CSRF token and depend on no
// session.** That is not an oversight: the token in the URL *is* the capability, exactly like
// `Design.share_token`. Attaching a session here would defeat the point — the customer has no
// account, and requiring one would put an account signup between them and the proof they are being
// asked to approve. The endpoints are rate-limited per IP server-side instead (§13.4).
//
// The payload is deliberately thin. A token holder has proved only that they hold the link, so it
// carries what is needed to *review a proof* — the order number, what was ordered, and the
// server-rendered PDF — and none of the customer's contact or payment details.

export const proofSchema = z.object({
  order_number: z.string(),
  status: z.string(),
  // The T9 proof PDF rendered server-side at true size (Rule 1). Null only while a re-proof is
  // still in flight.
  proof_url: z.string().nullable(),
  proof_sent_at: z.string().nullable(),
  proof_approved_at: z.string().nullable(),
  // Whether this token can still act — false once approved or rejected.
  is_pending: z.boolean(),
  quantity: z.number().int(),
  method: z.string().nullable(),
  stole_name_ar: z.string().nullable(),
  stole_name_en: z.string().nullable(),
  stole_hex: z.string().nullable(),
});

export type Proof = z.infer<typeof proofSchema>;

// Read the proof under review. Unknown, superseded and cleared tokens all answer a flat 404
// `proof.not_found` — the server refuses to distinguish them so the endpoint cannot be used as an
// oracle for guessing tokens, and the UI must not undo that by explaining which case it hit.
export function getProof(token: string): Promise<Proof> {
  return apiFetch(`/proof/${encodeURIComponent(token)}`, proofSchema);
}

// Approve — the **only** path in the whole system that sets `proof_approved_at` and opens the §8
// production gate. Staff cannot reach this state by any transition (backend
// `_CONFIGURED_TRANSITIONS`), which is what makes the gate a gate rather than a formality.
export function approveProof(token: string): Promise<Proof> {
  return apiFetch(`/proof/${encodeURIComponent(token)}/approve`, proofSchema, { method: "POST" });
}

// Ask for a change: the order returns to `payment_confirmed` and this link dies (the token is
// cleared server-side, so the page it was opened from cannot act again).
export function rejectProof(token: string, note: string | null): Promise<Proof> {
  return apiFetch(`/proof/${encodeURIComponent(token)}/reject`, proofSchema, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ note }),
  });
}
