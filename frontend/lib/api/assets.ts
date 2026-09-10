import { z } from "zod";

import { apiFetch } from "./client";
import { CSRF_HEADER } from "./auth";

// Zod mirror + fetchers for the §5.7 customer-image API (backend/app/api/assets.py). An asset is
// session-scoped like a design (Phase-3 Q6): a registered user or a guest session owns it, and one
// belonging to anybody else answers the same 404 as a missing one.
//
// Rule 1: nothing here is a print file. An upload is a *source asset*; the server embeds it at true
// millimetres in the production render. Rule 3: the canvas carries the returned `id` as `assetId`
// and the server ignores the `src` it draws with entirely, so an image the customer places is
// always one this server issued.

// §9's structured preflight shape, as `services/assets.build_preflight` records it for an image.
// **Not a verdict** — §5.7's rule is stated at the *placed* size, which an upload has no way to
// know. What it holds is the file's own pixels plus the same arithmetic inverted: the widest
// placement the floor allows, and the widest free of the "below 300" warning. The second is what
// the tool inserts at, so a newly placed image starts sharp.
export const imagePreflightSchema = z.object({
  kind: z.literal("image_dpi"),
  width_px: z.number().int(),
  height_px: z.number().int(),
  min_dpi: z.number(),
  warn_dpi: z.number(),
  max_placed_width_mm: z.number(),
  max_placed_height_mm: z.number(),
  ideal_placed_width_mm: z.number(),
  ideal_placed_height_mm: z.number(),
});

export type ImagePreflight = z.infer<typeof imagePreflightSchema>;

export const uploadedAssetSchema = z.object({
  id: z.string(),
  original_filename: z.string(),
  // A stored URL, never base64 (§13.3). Fabric fetches this to draw the bitmap; the server never
  // reads it back — it reads the row's storage key.
  stored_url: z.string(),
  mime: z.string(),
  size_bytes: z.number().int(),
  // Loosely typed at the edge because the column is a generic §9 preflight record; the image shape
  // above is applied by `readImagePreflight` where it is actually used.
  preflight_result: z.record(z.string(), z.unknown()),
  // §9's scan verdict: "pending", "clean" or "infected" (phase-7 T4). Staff access to the bytes is
  // gated on it; a customer checks out while it is still pending (D14).
  virus_scan_status: z.string(),
  created_at: z.string(),
});

export type UploadedAsset = z.infer<typeof uploadedAssetSchema>;

// §5.7's verdict for one image at one placed size. `fail` is a block, not a warning (phase-5 Q7):
// the same code refuses the design at quote, save, cart-add and checkout, so the badge this drives
// is a preview of the server's answer rather than an opinion of the client's.
export const dpiReportSchema = z.object({
  status: z.enum(["ok", "warn", "fail"]),
  effective_dpi: z.number(),
  dpi_x: z.number(),
  dpi_y: z.number(),
  placed_width_mm: z.number(),
  placed_height_mm: z.number(),
  min_dpi: z.number(),
  warn_dpi: z.number(),
});

export type DpiReport = z.infer<typeof dpiReportSchema>;

// The image-shaped view of a stored asset's preflight record, or null when it carries another
// shape. Parsed rather than cast: the column is generic, and a tool that assumed otherwise would
// insert an image at NaN millimetres.
export function readImagePreflight(asset: UploadedAsset): ImagePreflight | null {
  // contract: internal — `preflight_result` is a generic §9 record (`dict` in
  // `schemas/design.py`), so the schema describes the column and not this shape. What pins
  // the two together is `services/assets.build_preflight`, not the wire.
  const parsed = imagePreflightSchema.safeParse(asset.preflight_result);
  return parsed.success ? parsed.data : null;
}

// Upload one image (§5.7). Multipart, so no Content-Type header — the browser sets the boundary.
// The type is decided server-side by magic bytes, never by the filename (§13.6).
export function uploadAsset(file: File, csrfToken: string): Promise<UploadedAsset> {
  const body = new FormData();
  body.append("file", file);
  return apiFetch("/assets", uploadedAssetSchema, {
    method: "POST",
    headers: { [CSRF_HEADER]: csrfToken },
    body,
  });
}

// The §5.7 verdict at a placed size. Read-only and cheap, so the tool can re-ask it as the customer
// drags a handle; the *enforcing* copy is the server validator on every quote (Rule 3).
export function getDpiReport(
  assetId: string,
  widthMm: number,
  heightMm: number,
): Promise<DpiReport> {
  const query = new URLSearchParams({ width_mm: String(widthMm), height_mm: String(heightMm) });
  return apiFetch(
    `/assets/${encodeURIComponent(assetId)}/dpi-report?${query}`,
    dpiReportSchema,
  );
}

// §5.7 background removal (phase-5 Q8): returns a **new** asset with the white field knocked out to
// alpha. The original is retained, so the customer can go back to it. 409 when the shop has not
// enabled `configurator.background_removal` — which is why the tool reads that flag from
// `GET /configurator/config` before offering the button.
export function removeAssetBackground(
  assetId: string,
  csrfToken: string,
): Promise<UploadedAsset> {
  return apiFetch(`/assets/${encodeURIComponent(assetId)}/remove-background`, uploadedAssetSchema, {
    method: "POST",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

// Re-read one asset (owner-scoped — another session's asset answers the same 404 as a missing one).
//
// Its purpose is a **fresh `stored_url`**: `assets/` is a signed prefix (§13.5, phase-7 T10), so the
// URL is a bearer credential with a deadline and the server mints a new one on every read. The
// canvas loader calls this when a `loadFromJSON` of a client-held snapshot — undo/redo, or a
// stole-style remount — fails because the address in that snapshot has outlived its signature.
export function getAsset(assetId: string): Promise<UploadedAsset> {
  return apiFetch(`/assets/${encodeURIComponent(assetId)}`, uploadedAssetSchema);
}
