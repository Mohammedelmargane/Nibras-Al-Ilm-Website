import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { CSRF_HEADER } from "./auth";

// Zod mirror + fetchers for the §9 artwork routes (backend/app/api/uploads.py, phase-7 T5).
// Session-scoped exactly like `/assets` and `/designs`: a file belongs to a registered user or a
// guest session, and asking for one this session does not own answers the same generic 404 a
// missing one does.
//
// **Not a branch of `/assets`.** That takes a §5.7 *configurator image* — measured for DPI at a
// placed size and stored under the public `assets/` prefix because Fabric fetches it to draw. This
// takes a §9 *finished print file*: sniffed against a shop-editable accepted-type row (Rule 4),
// preflighted by §9's six checks, and stored under the **non-public** `artwork/` prefix. Which is
// why nothing here carries a URL or a storage key — a customer's print file is not something a
// browser fetches, and nothing has scanned it when it lands (§13.5).
//
// Rule 3: the acknowledgement this client sends at cart-add decides only whether the line is
// *accepted*. What is recorded is the warning set the **server** recomputes.

// One §9 check's answer. `code` is a machine key the client localizes through the `Preflight`
// message bag (`Preflight.<check>.<severity>`, D13) — never a sentence; `detail` carries the
// numbers that sentence interpolates. Loosely typed on purpose: the checks each carry a different
// detail shape, and `lib/preflight/findings` is the one place that reads into it.
export const preflightFindingSchema = z.object({
  code: z.string(),
  severity: z.string(),
  detail: z.record(z.string(), z.unknown()),
});

export type PreflightFinding = z.infer<typeof preflightFindingSchema>;

// The millimetres the DPI check was measured against, or null when no size was named — §9's
// headline check is stated "at the ordered size", so a file alone cannot answer it (D12).
export const checkedAtSizeSchema = z.object({
  width_mm: z.number(),
  height_mm: z.number(),
});

export const artworkAssetSchema = z.object({
  id: z.string(),
  original_filename: z.string(),
  // The sniffed format code and the label a human reads. They differ only for AI, which is a PDF
  // carrying its own name (D8).
  format: z.string(),
  label: z.string(),
  mime: z.string(),
  size_bytes: z.number().int(),
  checked_at_size: checkedAtSizeSchema.nullable(),
  // Always one entry per check, including the ones this format cannot answer (D11) — a report that
  // omitted what it could not inspect would read as a clean bill of health.
  findings: z.array(preflightFindingSchema),
  // §9's record of what the customer accepted, written at cart-add. Null means it never has been.
  acknowledged_warnings: z.array(z.string()).nullable(),
  acknowledged_at: z.string().nullable(),
  // `pending` until the §9 scan answers. It gates staff access, never this customer's checkout
  // (D14), so it is carried here and not acted on.
  virus_scan_status: z.string(),
  created_at: z.string(),
});

export type ArtworkAsset = z.infer<typeof artworkAssetSchema>;

// Upload one §9 print file. Multipart, so no Content-Type header — the browser sets the boundary.
// `variantId` is the size the customer has chosen; without it the DPI finding comes back
// `not_checked` with its reason.
export function uploadArtwork(
  file: File,
  variantId: number,
  csrfToken: string,
): Promise<ArtworkAsset> {
  const body = new FormData();
  body.append("file", file);
  return apiFetch(
    `/uploads/artwork${queryString({ variant_id: String(variantId) })}`,
    artworkAssetSchema,
    {
      method: "POST",
      headers: { [CSRF_HEADER]: csrfToken },
      body,
    },
  );
}

// Re-read one file's report at a different ordered size. The `assets/dpi-report` precedent, for the
// same reason: a verdict is never the file's own property, it is the file **paired with a size**,
// so switching A4 → A3 must not mean re-uploading. Read-only, and not the enforcing copy — cart-add
// and checkout recompute these findings whatever this route was asked (Rule 3).
export function getArtwork(assetId: string, variantId: number): Promise<ArtworkAsset> {
  return apiFetch(
    `/uploads/artwork/${encodeURIComponent(assetId)}${queryString({ variant_id: String(variantId) })}`,
    artworkAssetSchema,
  );
}
