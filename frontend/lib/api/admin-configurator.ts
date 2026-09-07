import { z } from "zod";

import { apiFetch } from "./client";
import { CSRF_HEADER, csrfJson } from "./auth";

// Zod mirrors of the admin configurator-inventory contract
// (`backend/app/schemas/admin_configurator.py`). Deliberately **not** the public shapes in
// `./configurator`: that one is locale-resolved to a single `name` and hides inactive rows, because
// it feeds the customer's editor. This is the bilingual passthrough an edit form needs — both
// `*_ar` and `*_en`, `is_active` exposed, retired rows included.
//
// `price_per_press` is integer minor units (dirham) and `stock_length_mm` integer millimetres, both
// passed straight through: no client-side pricing math (Rule 2), and the metre ⇄ mm conversion the
// restocking field needs lives in `lib/format/length`, not here.
//
// This file grows one surface at a time as the screens land. Vinyl colours are the first (§11's
// restocking); stoles, styles, colours, fonts, clip art and templates arrive with theirs.

// The vinyl finishes (`VinylFinish`). Structural, like `productTypeSchema` — a fixed domain the API
// validates, not the colour/price/stock business data Rule 4 governs. Its member *labels* are
// message keys, so the vocabulary is never spelled out in a component.
export const vinylFinishSchema = z.enum(["standard", "metallic", "glitter", "flock"]);
export type VinylFinish = z.infer<typeof vinylFinishSchema>;

export const VINYL_FINISHES = vinylFinishSchema.options;

export const adminVinylColorSchema = z.object({
  id: z.number().int(),
  name_ar: z.string(),
  name_en: z.string(),
  // "#RRGGBB" or "#RRGGBBAA" — the swatch fill.
  hex: z.string(),
  finish: vinylFinishSchema,
  // Cost of one press pass, integer dirham (§4's `press_pass_cost`).
  price_per_press: z.number().int(),
  // Remaining roll length in integer millimetres. §5.1's rule only needs `> 0` (a stocked swatch
  // versus a greyed one); the shop reads and edits it in metres.
  stock_length_mm: z.number().int(),
  is_active: z.boolean(),
});

export const adminVinylColorListSchema = z.array(adminVinylColorSchema);

export type AdminVinylColor = z.infer<typeof adminVinylColorSchema>;

// Create carries every field; update is partial, matching the backend's `exclude_unset` PATCH, so
// an untouched column is never clobbered.
export type VinylColorCreateInput = {
  name_ar: string;
  name_en: string;
  hex: string;
  finish: VinylFinish;
  price_per_press: number;
  stock_length_mm: number;
  is_active: boolean;
};

export type VinylColorUpdateInput = Partial<VinylColorCreateInput>;

export function listAdminVinylColors(): Promise<AdminVinylColor[]> {
  return apiFetch("/admin/configurator/vinyl-colors", adminVinylColorListSchema);
}

export function createVinylColor(
  payload: VinylColorCreateInput,
  csrfToken: string,
): Promise<AdminVinylColor> {
  return apiFetch(
    "/admin/configurator/vinyl-colors",
    adminVinylColorSchema,
    csrfJson("POST", csrfToken, payload),
  );
}

export function updateVinylColor(
  id: number,
  payload: VinylColorUpdateInput,
  csrfToken: string,
): Promise<AdminVinylColor> {
  return apiFetch(
    `/admin/configurator/vinyl-colors/${id}`,
    adminVinylColorSchema,
    csrfJson("PATCH", csrfToken, payload),
  );
}

// Soft-delete (deactivate) — the row is never removed, because a placed design resolves its vinyl
// colours by id. Returns the updated row.
export function deactivateVinylColor(
  id: number,
  csrfToken: string,
): Promise<AdminVinylColor> {
  return apiFetch(`/admin/configurator/vinyl-colors/${id}`, adminVinylColorSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}
