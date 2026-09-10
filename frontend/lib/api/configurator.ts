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

// One print area of a style (§5.4). The enum-ish fields are kept as raw strings, like
// `allowed_methods`, so a vocabulary the server grows never fails the parse (Rule 4).
export const panelSchema = z.object({
  role: z.string(),
  print_area_width_mm: z.number().int(),
  print_area_height_mm: z.number().int(),
  orientation: z.string(),
  line_policy: z.string(),
  default_align: z.string(),
});

export const stoleStyleSchema = z.object({
  id: z.number().int(),
  code: z.string(),
  name: z.string(),
  panel_gap_mm: z.number().int(),
  cross_align: z.string(),
  panels: z.array(panelSchema).min(1),
});

// One fabric colour, independent of how the stole is cut (§5.1).
export const stoleColourSchema = z.object({
  id: z.number().int(),
  name: z.string(),
  // "#RRGGBB(AA)" — bound to the preview backdrop fill (§5.6 / Q12).
  hex: z.string(),
  fabric_type: z.string(),
  // The §5.1 rule input: availableMethods = colour.allowed_methods. Kept as raw strings (not the
  // enum) so an unknown future method from the DB never fails the parse (Rule 4).
  allowed_methods: z.array(z.string()),
});

// One purchasable stole: a colour cut in a style, at that pair's price. `id` is the
// `stole_base_id` a design and a quote name.
export const stoleSchema = z.object({
  id: z.number().int(),
  style_id: z.number().int(),
  colour_id: z.number().int(),
  base_price: z.number().int(),
});

// Two dimensions plus the matrix (§5.1, §4): the pickers render `styles` and `colours`, and
// `stoles` is every pair the shop actually sells — so a combination with no entry is one the
// customer cannot choose, without a separate availability flag to fall out of step.
export const stoleListSchema = z.object({
  styles: z.array(stoleStyleSchema),
  colours: z.array(stoleColourSchema),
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
// (Q8), the locale-resolved per-method disabled-reason tooltips (Q9) keyed by method value, and the
// §5.7 background-removal capability flag (phase-5 Q8) — the image tool shows that button only when
// the shop has switched the tool on, rather than offering one the server would answer 409 to.
export const configSchema = z.object({
  max_vinyl_colors: z.number().int(),
  method_disabled_reasons: z.record(z.string(), z.string()),
  background_removal: z.boolean(),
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

// A clip-art mark as the picker consumes it (§5.7). `svg_path` is the normalised, closed-contour
// path `d` string in millimetres (T3) — rendered as a thumbnail and turned into a `fabric.Path` on
// insert. The canvas then carries only a `clipArtId` reference; the server re-resolves this geometry
// from the row at validate/render (phase-5 Q3 / Rule 3), so the browser copy is a display + insert
// convenience, never the print authority.
export const clipArtSchema = z.object({
  id: z.number().int(),
  name: z.string(),
  category: z.string(),
  svg_path: z.string(),
  view_width_mm: z.number().int(),
  view_height_mm: z.number().int(),
});

// The bare array `GET /configurator/fonts` answers with. Named rather than inlined at the call
// site so the T20 contract check can resolve it to the mirror it is comparing (phase-7 T20).
export const fontListSchema = z.array(fontSchema);

export const clipArtListSchema = z.object({
  items: z.array(clipArtSchema),
  total: z.number().int(),
  // Distinct active categories (unfiltered) for the picker's category chips.
  categories: z.array(z.string()),
  locale: z.enum(["ar", "en"]),
});

// A pre-built design as the picker consumes it (§5.7). Deliberately **without** `canvas_json`: the
// card is all the picker needs, and the design itself arrives from POST /designs/from-template,
// which copies it server-side and re-validates it (Rule 3). `stole_base_id` and `method` are here
// because loading a template *switches the customer to them* — the pickers are restored from the
// pair exactly as they are when resuming a saved design.
export const templateSchema = z.object({
  id: z.number().int(),
  name: z.string(),
  category: z.string(),
  thumbnail_url: z.string().nullable(),
  stole_base_id: z.number().int(),
  method: z.string(),
});

export const templateListSchema = z.object({
  items: z.array(templateSchema),
  // Distinct categories over the offerable set (unfiltered) for the picker's chips.
  categories: z.array(z.string()),
  locale: z.enum(["ar", "en"]),
});

export type Stole = z.infer<typeof stoleSchema>;
export type StoleList = z.infer<typeof stoleListSchema>;
export type VinylColor = z.infer<typeof vinylColorSchema>;
export type VinylColorList = z.infer<typeof vinylColorListSchema>;
export type DesignFont = z.infer<typeof fontSchema>;
export type ConfiguratorConfig = z.infer<typeof configSchema>;
export type ClipArt = z.infer<typeof clipArtSchema>;
export type ClipArtList = z.infer<typeof clipArtListSchema>;
export type DesignTemplate = z.infer<typeof templateSchema>;
export type DesignTemplateList = z.infer<typeof templateListSchema>;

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

// `GET /configurator/clip-art` — bilingual search (`q` hits name_ar + name_en), category filter and
// pagination; active-only, locale-resolved. `categories` in the response drives the picker's chips.
export function getClipArt(params: {
  locale: Locale;
  q?: string;
  category?: string;
  limit?: number;
  offset?: number;
}): Promise<ClipArtList> {
  const query = queryString({
    locale: params.locale,
    q: params.q || undefined,
    category: params.category || undefined,
    limit: params.limit === undefined ? undefined : String(params.limit),
    offset: params.offset === undefined ? undefined : String(params.offset),
  });
  return apiFetch(`/configurator/clip-art${query}`, clipArtListSchema);
}

// `GET /configurator/templates` — the pre-built designs a customer can start from (§5.7). Only
// templates that can actually be loaded are returned (the server drops any whose stole was retired
// or whose method the fabric no longer allows), so every card in the picker is a live offer.
export function getTemplates(params: {
  locale: Locale;
  category?: string;
}): Promise<DesignTemplateList> {
  const query = queryString({
    locale: params.locale,
    category: params.category || undefined,
  });
  return apiFetch(`/configurator/templates${query}`, templateListSchema);
}

// `GET /configurator/fonts` returns a bare array (no list wrapper — fonts carry no locale/currency).
// `supportsArabic` is the §5.7 filter, applied when the text contains Arabic.
export function getFonts(supportsArabic?: boolean): Promise<DesignFont[]> {
  const supports_arabic = supportsArabic === undefined ? undefined : String(supportsArabic);
  return apiFetch(`/configurator/fonts${queryString({ supports_arabic })}`, fontListSchema);
}
