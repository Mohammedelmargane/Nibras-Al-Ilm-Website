import { z } from "zod";

import { apiFetch } from "./client";
import { rowIssueSchema } from "./personalization";

// Zod mirror of the **public** §7 class link (backend/app/api/personalization.py `public_router`,
// Phase-6 T9) — "the class representative shares a link; classmates enter their own names into a
// form and the entries collect into the set automatically".
//
// **No session, no account, no CSRF token**, the same shape `lib/api/proof.ts` has and for the same
// reason: the set's `share_token` in the URL *is* the capability (phase-6 Q11), and putting a
// signup in front of a graduate typing their own name would defeat the feature. Rate-limited per IP
// server-side instead (§13.4), in its own budget so a class arriving through one campus NAT cannot
// exhaust the representative's.
//
// **What is absent is the design (phase-6 Q12).** A class list is personal data and this link is
// unauthenticated and freely forwardable, so the payloads below carry no roster, no row count (it
// tells a stranger how large the class is and how many have answered), no set id, and no master
// design id or `canvas_json`. That last one is why the confirmation a classmate sees is the
// master's *thumbnail* beside their own values, and not the drawn preview the representative's
// table offers: `RowPreview` reads the master canvas through the owner-scoped `/designs/{id}`,
// which this audience must not be handed (Q11 — a design token opens the editor; a class token
// opens a form).
//
// **Rule 3 lives here too.** A classmate sends *values*. Nothing in this module carries substituted
// text, a font size or a price; the canvas that reaches a print file is built server-side inside
// the checkout transaction, from the master and the validated row.

// What the link opens on: which fields to fill in, and which stole the names go on.
export const classLinkSchema = z.object({
  // The master's marked fields, in canvas order — the form's inputs and the only keys a submission
  // may carry. Read off the master by the server, so this is the authority the form is built from
  // (Rule 4 — there is no list of field keys anywhere in this codebase).
  fields: z.array(z.string()),
  stole_name_ar: z.string(),
  stole_name_en: z.string(),
  thumbnail_url: z.string().nullable(),
  // Reported rather than turned into a 404: a classmate who arrives after the order was placed
  // needs to be told *that*, because a dead link sends them back to the representative for a link
  // that was never broken.
  entries_open: z.boolean(),
});

export type ClassLink = z.infer<typeof classLinkSchema>;

// The submitter's **own** row and the server's verdict on it — never anyone else's (Q12). No
// `row_index`: a row's place in the table is a running count of how many classmates have already
// answered, which is the same disclosure `classLinkSchema` omits `row_count` to avoid.
export const classEntrySchema = z.object({
  // The **stored** row, not the submitted payload: a field left out is stored as `""` and reported
  // as its own `row_field_empty`, so echoing what was sent would show someone a row the roster
  // does not hold.
  values: z.record(z.string(), z.string()),
  status: z.enum(["ok", "warning", "error"]),
  blocks_checkout: z.boolean(),
  issues: z.array(rowIssueSchema),
  // Master object index → the size that object is pressed at for this row (Q10, auto-shrink never
  // grow). Mirrored because it is the wire contract; the confirmation reads the verdicts, which
  // already carry the fitted millimetres in a form a person can read.
  fitted_sizes: z.record(z.string(), z.number()),
  // The box width that object gets for this row (T16) — mirrored for the same reason, and used by
  // the confirmation's own preview of the person's stole.
  fitted_widths: z.record(z.string(), z.number()),
});

export type ClassEntry = z.infer<typeof classEntrySchema>;

// Open the link. Unknown and malformed tokens answer the same `personalization.set_not_found`, so
// the endpoint cannot be used as an oracle for guessing tokens — and the page must not undo that by
// explaining which case it hit.
export function getClassLink(token: string): Promise<ClassLink> {
  return apiFetch(`/class/${encodeURIComponent(token)}`, classLinkSchema);
}

// Append one graduate's own row (§7 supporting). One-shot: there is no update and no delete on this
// surface (Q13 — an edit capability would need a per-entry credential, and the representative can
// correct any row from their own table in seconds). A key the master does not declare is refused
// with `personalization.unknown_field` rather than dropped, and a roster that checkout has closed
// answers `409 personalization.entries_closed`.
export function submitClassEntry(
  token: string,
  values: Record<string, string>,
): Promise<ClassEntry> {
  return apiFetch(`/class/${encodeURIComponent(token)}/entries`, classEntrySchema, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values }),
  });
}
