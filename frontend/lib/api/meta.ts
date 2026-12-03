import { z } from "zod";

import { apiFetch } from "./client";

// Mirrors the backend GET /meta contract (backend/app/api/meta.py). Currency here is the
// backend's source of truth; the frontend asserts its own env against it (see CurrencyEnvCheck).

// One §9 artwork format the shop accepts, straight off the `upload.accepted_types` Setting row.
// This exists so that **no format is named in TypeScript** (Rule 4): the §9 upload widget builds
// its `accept` attribute and its "we accept …" line from this list, and the shop can narrow or
// widen it by editing a row with no deploy. `pdf` carries `ai` because a modern `.ai` file *is* a
// PDF (D8). The extensions are a picker hint and display copy only — the server decides the type
// from the file's magic bytes and never from its name (§13.6).
export const acceptedArtworkTypeSchema = z.object({
  format: z.string(),
  content_type: z.string(),
  extensions: z.array(z.string()),
});

export type AcceptedArtworkType = z.infer<typeof acceptedArtworkTypeSchema>;

export const siteMetaSchema = z.object({
  currency: z.object({
    code: z.string(),
    minor_unit_scale: z.number().int(),
  }),
  default_locale: z.string(),
  locales: z.array(z.string()),
  // The §9 upload rules (§9's "max size configurable, default 50 MB"). `max_bytes` lets the widget
  // refuse an oversized file before spending the upload rather than after; the server enforces the
  // same cap regardless (`artwork.max_upload_bytes`).
  upload: z.object({
    accepted_types: z.array(acceptedArtworkTypeSchema),
    max_bytes: z.number().int(),
  }),
});

export type SiteMeta = z.infer<typeof siteMetaSchema>;

export function getMeta(): Promise<SiteMeta> {
  return apiFetch("/meta", siteMetaSchema);
}
