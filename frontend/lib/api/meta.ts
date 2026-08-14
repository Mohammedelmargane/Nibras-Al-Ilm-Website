import { z } from "zod";

import { apiFetch } from "./client";

// Mirrors the backend GET /meta contract (backend/app/api/meta.py). Currency here is the
// backend's source of truth; the frontend asserts its own env against it (see CurrencyEnvCheck).
export const siteMetaSchema = z.object({
  currency: z.object({
    code: z.string(),
    minor_unit_scale: z.number().int(),
  }),
  default_locale: z.string(),
  locales: z.array(z.string()),
});

export type SiteMeta = z.infer<typeof siteMetaSchema>;

export function getMeta(): Promise<SiteMeta> {
  return apiFetch("/meta", siteMetaSchema);
}
