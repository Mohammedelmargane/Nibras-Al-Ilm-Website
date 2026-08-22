import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { currencySchema } from "./cart";
import type { Locale } from "../../i18n/routing";

// Zod schemas mirroring the T3 configurator read contract (backend/app/schemas/configurator.py).
// The backend resolves each bilingual *_ar/*_en pair to one locale string, so these carry a plain
// `name`. Money (`base_price`, `price_per_press`) and `stock_length_mm` are integer minor units
// passed straight through — display hints only, no client pricing math (Rule 2 / §5.4). The
// configured-stole price comes from POST /pricing/quote (T5), never computed here.

// The two print methods (§5.1 / Q10 — a structural enum; the data-driven gate is a stole's
// `allowed_methods`). Shared by the store's `selectedMethod` and T9's method selector.
export const printMethodSchema = z.enum(["sublimation", "vinyl"]);
export type PrintMethod = z.infer<typeof printMethodSchema>;

export const stoleSchema = z.object({
  id: z.number().int(),
  name: z.string(),
  // "#RRGGBB(AA)" — bound to the preview backdrop fill (§5.6 / Q12).
  hex: z.string(),
  fabric_type: z.string(),
  // The §5.1 rule input: availableMethods = stole.allowed_methods. Kept as raw strings (not the
  // enum) so an unknown future method from the DB never fails the parse (Rule 4).
  allowed_methods: z.array(z.string()),
  // Platen limits in integer millimetres — the dashed print-area rect the canvas draws (§5.4).
  print_area_width_mm: z.number().int(),
  print_area_height_mm: z.number().int(),
  base_price: z.number().int(),
});

export const stoleListSchema = z.object({
  stoles: z.array(stoleSchema),
  currency: currencySchema,
  locale: z.enum(["ar", "en"]),
});

export const vinylColorSchema = z.object({
  id: z.number().int(),
  name: z.string(),
  hex: z.string(),
  finish: z.string(),
  price_per_press: z.number().int(),
  // Remaining roll length in integer millimetres (the mm-on-the-wire convention, §5.4). The §5.1
  // swatch rule only needs `> 0` to decide active vs greyed-out.
  stock_length_mm: z.number().int(),
});

export const vinylColorListSchema = z.object({
  colors: z.array(vinylColorSchema),
  currency: currencySchema,
  locale: z.enum(["ar", "en"]),
});

// The §5.1 rule-engine config the UI can't derive from a stole row (Rule 4): the vinyl-colour cap
// (Q8) and the locale-resolved per-method disabled-reason tooltips (Q9), keyed by method value.
export const configSchema = z.object({
  max_vinyl_colors: z.number().int(),
  method_disabled_reasons: z.record(z.string(), z.string()),
  locale: z.enum(["ar", "en"]),
});

export const fontSchema = z.object({
  id: z.number().int(),
  // A family identifier, not translated content — matches the pinned DesignFont / Fabric fontFamily.
  family_name: z.string(),
  supports_arabic: z.boolean(),
  google_font_name: z.string().nullable(),
  file_path: z.string(),
});

export type Stole = z.infer<typeof stoleSchema>;
export type StoleList = z.infer<typeof stoleListSchema>;
export type VinylColor = z.infer<typeof vinylColorSchema>;
export type VinylColorList = z.infer<typeof vinylColorListSchema>;
export type DesignFont = z.infer<typeof fontSchema>;
export type ConfiguratorConfig = z.infer<typeof configSchema>;

// Typed fetchers for the T3 public read endpoints (unauthenticated, active-only, locale-resolved).
export function getStoles(locale: Locale): Promise<StoleList> {
  return apiFetch(`/configurator/stoles${queryString({ locale })}`, stoleListSchema);
}

export function getConfig(locale: Locale): Promise<ConfiguratorConfig> {
  return apiFetch(`/configurator/config${queryString({ locale })}`, configSchema);
}

export function getVinylColors(locale: Locale): Promise<VinylColorList> {
  return apiFetch(`/configurator/vinyl-colors${queryString({ locale })}`, vinylColorListSchema);
}

// `GET /configurator/fonts` returns a bare array (no list wrapper — fonts carry no locale/currency).
// `supportsArabic` is the §5.7 filter, applied when the text contains Arabic.
export function getFonts(supportsArabic?: boolean): Promise<DesignFont[]> {
  const supports_arabic = supportsArabic === undefined ? undefined : String(supportsArabic);
  return apiFetch(`/configurator/fonts${queryString({ supports_arabic })}`, z.array(fontSchema));
}
