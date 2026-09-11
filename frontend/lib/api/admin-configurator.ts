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
// This file grew one surface at a time as the screens landed. Vinyl colours were the first (§11's
// restocking); a stole's three resources followed, then design fonts, and clip art and templates
// last. §11's configurator-inventory list is covered end to end here.

// --- Stole styles, fabric colours and the pairs they make -------------------
// A stole is a **colour cut in a style**, so three resources describe it and the screens mirror
// that: `/stole-colours` is the fabric, `/stole-styles` is the cut (a named, ordered set of print
// areas), and `/stoles` is one cell of the matrix — the pair the shop actually sells, at its own
// price.

// The panel vocabulary, mirroring `core/panels` (and `lib/canvas/panels`, which types the same
// values for the editor). Structural like `vinylFinishSchema`: the *sizes* are shop data a form
// types, the behaviours a panel can have are a fixed domain the API validates. Labels are message
// keys, so no role or policy is ever spelled out in a component.
export const panelRoleSchema = z.enum(["LEFT", "RIGHT", "BACK", "BAND"]);
export const textOrientationSchema = z.enum(["ALONG_LENGTH", "HORIZONTAL"]);
export const linePolicySchema = z.enum(["SINGLE_LINE_AUTOFIT", "MULTI_LINE_WRAP"]);
// Logical, never left/right (Rule 5) — a panel's default alignment resolves against the text's own
// direction.
export const textAlignSchema = z.enum(["start", "center", "end"]);
export const crossAlignSchema = z.enum(["TOP", "CENTER"]);

export type PanelRole = z.infer<typeof panelRoleSchema>;
export type TextOrientation = z.infer<typeof textOrientationSchema>;
export type LinePolicy = z.infer<typeof linePolicySchema>;
export type TextAlign = z.infer<typeof textAlignSchema>;
export type CrossAlign = z.infer<typeof crossAlignSchema>;

export const PANEL_ROLES = panelRoleSchema.options;
export const TEXT_ORIENTATIONS = textOrientationSchema.options;
export const LINE_POLICIES = linePolicySchema.options;
export const TEXT_ALIGNS = textAlignSchema.options;
export const CROSS_ALIGNS = crossAlignSchema.options;

// The print methods a fabric permits (§5.1). Structural (Q10) — two spec'd technologies, not the
// colour/price data Rule 4 governs; the same enum `lib/api/configurator` mirrors for the editor.
export const printMethodSchema = z.enum(["sublimation", "vinyl"]);
export type PrintMethod = z.infer<typeof printMethodSchema>;

export const PRINT_METHODS = printMethodSchema.options;

// One print area as the server returns it. `position` is derived from the array order on write and
// never sent, so a form never has to keep it in step.
export const adminStolePanelSchema = z.object({
  id: z.number().int(),
  position: z.number().int(),
  role: panelRoleSchema,
  print_area_width_mm: z.number().int(),
  print_area_height_mm: z.number().int(),
  orientation: textOrientationSchema,
  line_policy: linePolicySchema,
  default_align: textAlignSchema,
});

export const adminStoleStyleSchema = z.object({
  id: z.number().int(),
  // Stable machine identifier (STANDARD / THREE_PLACE / …) — an identifier, so not bilingual.
  code: z.string(),
  name_ar: z.string(),
  name_en: z.string(),
  // The catalogue product whose `PriceTier` ladder tiers a configured line of this cut (Phase-6
  // Q2). Null means no volume break.
  product_id: z.number().int().nullable(),
  panel_gap_mm: z.number().int(),
  cross_align: crossAlignSchema,
  is_active: z.boolean(),
  panels: z.array(adminStolePanelSchema),
});

export const adminStoleStyleListSchema = z.array(adminStoleStyleSchema);

export const adminStoleColourSchema = z.object({
  id: z.number().int(),
  name_ar: z.string(),
  name_en: z.string(),
  // "#RRGGBB" or "#RRGGBBAA" — the fabric swatch.
  hex: z.string(),
  fabric_type: z.string(),
  allowed_methods: z.array(printMethodSchema),
  is_active: z.boolean(),
});

export const adminStoleColourListSchema = z.array(adminStoleColourSchema);

// One cell of the style x colour matrix. Carries only the two ids: the screen joins them against
// the style and colour lists it already holds, rather than the API denormalising labels that would
// then need keeping in step.
export const adminStoleSchema = z.object({
  id: z.number().int(),
  stole_colour_id: z.number().int(),
  stole_style_id: z.number().int(),
  // Integer minor units (dirham) — the pair's own price (§4). Passed straight through; no
  // client-side pricing math (Rule 2).
  base_price: z.number().int(),
  stock_qty: z.number().int(),
  is_active: z.boolean(),
});

export const adminStoleListSchema = z.array(adminStoleSchema);

export type AdminStolePanel = z.infer<typeof adminStolePanelSchema>;
export type AdminStoleStyle = z.infer<typeof adminStoleStyleSchema>;
export type AdminStoleColour = z.infer<typeof adminStoleColourSchema>;
export type AdminStole = z.infer<typeof adminStoleSchema>;

// One panel on the wire: no `id`, no `position` — the server derives order from the array.
export type StolePanelInput = {
  role: PanelRole;
  print_area_width_mm: number;
  print_area_height_mm: number;
  orientation: TextOrientation;
  line_policy: LinePolicy;
  default_align: TextAlign;
};

// A style's whole geometry, replaced atomically: the panel list, the gap and the cross-axis
// alignment are one thing, because a design's absolute canvas coordinates are meaningless without
// every one of them.
export type StoleStyleGeometryInput = {
  panels: StolePanelInput[];
  panel_gap_mm: number;
  cross_align: CrossAlign;
};

export type StoleStyleCreateInput = StoleStyleGeometryInput & {
  code: string;
  name_ar: string;
  name_en: string;
  product_id: number | null;
  is_active: boolean;
};

// Update carries no geometry at all (phase-7 D24): moving a panel under a saved design silently
// changes where that design's ink lands, so geometry goes through `replaceStoleStylePanels`, which
// is the one call that refuses once a design references the style.
export type StoleStyleUpdateInput = Partial<{
  code: string;
  name_ar: string;
  name_en: string;
  product_id: number | null;
  is_active: boolean;
}>;

export type StoleColourCreateInput = {
  name_ar: string;
  name_en: string;
  hex: string;
  fabric_type: string;
  allowed_methods: PrintMethod[];
  is_active: boolean;
};

export type StoleColourUpdateInput = Partial<StoleColourCreateInput>;

export type StoleCreateInput = {
  stole_colour_id: number;
  stole_style_id: number;
  base_price: number;
  stock_qty: number;
  is_active: boolean;
};

export type StoleUpdateInput = Partial<StoleCreateInput>;

export function listAdminStoleColours(): Promise<AdminStoleColour[]> {
  return apiFetch("/admin/configurator/stole-colours", adminStoleColourListSchema);
}

export function createStoleColour(
  payload: StoleColourCreateInput,
  csrfToken: string,
): Promise<AdminStoleColour> {
  return apiFetch(
    "/admin/configurator/stole-colours",
    adminStoleColourSchema,
    csrfJson("POST", csrfToken, payload),
  );
}

export function updateStoleColour(
  id: number,
  payload: StoleColourUpdateInput,
  csrfToken: string,
): Promise<AdminStoleColour> {
  return apiFetch(
    `/admin/configurator/stole-colours/${id}`,
    adminStoleColourSchema,
    csrfJson("PATCH", csrfToken, payload),
  );
}

// Soft-delete (retire the fabric). The row is never removed: a placed design resolves its stole by
// id, and the edge is RESTRICT.
export function deactivateStoleColour(id: number, csrfToken: string): Promise<AdminStoleColour> {
  return apiFetch(`/admin/configurator/stole-colours/${id}`, adminStoleColourSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

export function listAdminStoleStyles(): Promise<AdminStoleStyle[]> {
  return apiFetch("/admin/configurator/stole-styles", adminStoleStyleListSchema);
}

export function createStoleStyle(
  payload: StoleStyleCreateInput,
  csrfToken: string,
): Promise<AdminStoleStyle> {
  return apiFetch(
    "/admin/configurator/stole-styles",
    adminStoleStyleSchema,
    csrfJson("POST", csrfToken, payload),
  );
}

export function updateStoleStyle(
  id: number,
  payload: StoleStyleUpdateInput,
  csrfToken: string,
): Promise<AdminStoleStyle> {
  return apiFetch(
    `/admin/configurator/stole-styles/${id}`,
    adminStoleStyleSchema,
    csrfJson("PATCH", csrfToken, payload),
  );
}

// Replace a style's whole geometry. Answers `admin.style_in_use` (409) once a design references the
// style — the freeze is structural, so this is the only call that can raise it.
export function replaceStoleStylePanels(
  id: number,
  payload: StoleStyleGeometryInput,
  csrfToken: string,
): Promise<AdminStoleStyle> {
  return apiFetch(
    `/admin/configurator/stole-styles/${id}/panels`,
    adminStoleStyleSchema,
    csrfJson("PUT", csrfToken, payload),
  );
}

// Soft-delete (retire the cut). Always allowed, including while designs reference it: the public
// read layer stops offering the pairs and placed orders keep rendering from their frozen snapshot.
export function deactivateStoleStyle(id: number, csrfToken: string): Promise<AdminStoleStyle> {
  return apiFetch(`/admin/configurator/stole-styles/${id}`, adminStoleStyleSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

export function listAdminStoles(): Promise<AdminStole[]> {
  return apiFetch("/admin/configurator/stoles", adminStoleListSchema);
}

export function createStole(payload: StoleCreateInput, csrfToken: string): Promise<AdminStole> {
  return apiFetch(
    "/admin/configurator/stoles",
    adminStoleSchema,
    csrfJson("POST", csrfToken, payload),
  );
}

export function updateStole(
  id: number,
  payload: StoleUpdateInput,
  csrfToken: string,
): Promise<AdminStole> {
  return apiFetch(
    `/admin/configurator/stoles/${id}`,
    adminStoleSchema,
    csrfJson("PATCH", csrfToken, payload),
  );
}

// Soft-delete (stop offering the pair). A pair the shop does not sell has no row, but one it has
// sold keeps its row: designs and order items name it by id.
export function deactivateStole(id: number, csrfToken: string): Promise<AdminStole> {
  return apiFetch(`/admin/configurator/stoles/${id}`, adminStoleSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

// --- Design fonts -----------------------------------------------------------
// The families the text tool offers (§5.7) and the render tier shapes with (§5.8-6). Unlike every
// other surface here, **create is multipart**: the row is metadata over a binary, and the binary is
// judged by its magic bytes rather than its filename (§13.6). Only metadata is editable afterwards
// — a replacement binary is a different font, because a family plus its sha256 *is* the identity
// ADR-001's two-tier guard checks.

export const adminFontSchema = z.object({
  id: z.number().int(),
  // The Fabric `fontFamily` string and the render tier's lookup key — an identifier, not
  // translated content, so it is not bilingual.
  family_name: z.string(),
  supports_arabic: z.boolean(),
  google_font_name: z.string().nullable(),
  // §4's `font_licensing_surcharge` for this family, integer dirham. The rate hangs on the row it
  // describes, exactly as a vinyl colour's `price_per_press` does (Rule 4). 0 for a face the shop
  // owns outright, which is every seeded one.
  licensing_fee: z.number().int(),
  // A stored URL, never base64 (§13.3). The editor loads the face from here.
  file_path: z.string(),
  // SHA-256 of the uploaded binary — the identity half of the §5.8-6 guard. Null only for a row
  // written before the column existed.
  file_sha256: z.string().nullable(),
  is_active: z.boolean(),
});

export const adminFontListSchema = z.array(adminFontSchema);

export type AdminFont = z.infer<typeof adminFontSchema>;

// Create carries the binary; the rest arrive beside it as multipart form parts.
export type FontCreateInput = {
  file: File;
  family_name: string;
  supports_arabic: boolean;
  // The Google Fonts family this face corresponds to, when it is one — used for the DOM preview,
  // never fetched at render time. Empty means "not a Google font", and is sent as an omitted part
  // rather than an empty string, so the column stays null.
  google_font_name: string;
  // Dirham, already converted from the LYD the form collects.
  licensing_fee: number;
};

// Update is metadata only: the binary and its hash are fixed at create.
export type FontUpdateInput = Partial<{
  family_name: string;
  supports_arabic: boolean;
  google_font_name: string | null;
  // Editable unlike the binary: a licence is renegotiated without the face changing.
  licensing_fee: number;
  is_active: boolean;
}>;

export function listAdminFonts(): Promise<AdminFont[]> {
  return apiFetch("/admin/configurator/fonts", adminFontListSchema);
}

// Multipart, like the product image upload: the browser sets the Content-Type and its boundary, so
// only the CSRF header is sent (§13.7). The bytes are magic-byte validated and stored server-side
// and only the URL is persisted (§13.3, §13.6).
export function createFont(payload: FontCreateInput, csrfToken: string): Promise<AdminFont> {
  const form = new FormData();
  form.append("file", payload.file);
  form.append("family_name", payload.family_name);
  // FastAPI parses a bool form part from these spellings; the checkbox is not a string the API
  // would otherwise see.
  form.append("supports_arabic", payload.supports_arabic ? "true" : "false");
  if (payload.google_font_name !== "") {
    form.append("google_font_name", payload.google_font_name);
  }
  form.append("licensing_fee", String(payload.licensing_fee));
  return apiFetch("/admin/configurator/fonts", adminFontSchema, {
    method: "POST",
    headers: { [CSRF_HEADER]: csrfToken },
    body: form,
  });
}

export function updateFont(
  id: number,
  payload: FontUpdateInput,
  csrfToken: string,
): Promise<AdminFont> {
  return apiFetch(
    `/admin/configurator/fonts/${id}`,
    adminFontSchema,
    csrfJson("PATCH", csrfToken, payload),
  );
}

// Soft-delete (retire the family). Never a hard delete: a saved design names its font by family,
// and a retired row still has to resolve for a quote, a proof and a print run.
export function deactivateFont(id: number, csrfToken: string): Promise<AdminFont> {
  return apiFetch(`/admin/configurator/fonts/${id}`, adminFontSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

// --- Vinyl colours ----------------------------------------------------------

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
export function deactivateVinylColor(id: number, csrfToken: string): Promise<AdminVinylColor> {
  return apiFetch(`/admin/configurator/vinyl-colors/${id}`, adminVinylColorSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

// --- Clip art ---------------------------------------------------------------
// §5.7's "searchable SVG library from the `ClipArt` table, recolourable". The admin shape carries
// what the public one (`./configurator.clipArtSchema`) has no use for: both names, `is_active`, and
// the content hash.
//
// **`svg_path` is geometry, not a URL.** An SVG is an executable document, so `core/svgclipart`
// reduces the upload to closed contours in millimetres and the document itself is *discarded* —
// nothing unsanitised is ever stored or servable. That normalised path `d` string is what the row
// holds, what the picker draws, and what the render tier cuts, which is why the admin table can
// draw the mark from the row alone with no fetch and no `<img src>`.

export const adminClipArtSchema = z.object({
  id: z.number().int(),
  name_ar: z.string(),
  name_en: z.string(),
  // Free-text shop data, not an enum (Rule 4) — the picker's category chips are whatever has been
  // typed here.
  category: z.string(),
  // The normalised, closed-contour path `d` string, in millimetres (§5.4's "1 canvas unit = 1 mm").
  svg_path: z.string(),
  // The mark's integer mm extents — the `viewBox` a thumbnail is drawn in.
  view_width_mm: z.number().int(),
  view_height_mm: z.number().int(),
  // sha256 of the normalised geometry: the mark's identity, the same role `file_sha256` plays for a
  // font. Two rows with this value equal are the same drawing whatever they are named.
  content_sha256: z.string(),
  is_active: z.boolean(),
});

export const adminClipArtListSchema = z.array(adminClipArtSchema);

export type AdminClipArt = z.infer<typeof adminClipArtSchema>;

// Create is multipart, because the geometry comes from a file the server has to read and judge.
export type ClipArtCreateInput = {
  file: File;
  name_ar: string;
  name_en: string;
  category: string;
};

// Update is metadata only: the geometry, its extents and its hash are derived from the upload and
// fixed at create, exactly as a font's binary is. A different drawing is a different mark.
export type ClipArtUpdateInput = Partial<{
  name_ar: string;
  name_en: string;
  category: string;
  is_active: boolean;
}>;

export function listAdminClipArt(): Promise<AdminClipArt[]> {
  return apiFetch("/admin/configurator/clip-art", adminClipArtListSchema);
}

// Multipart, like `createFont`: the browser sets the Content-Type and its boundary, so only the
// CSRF header is sent (§13.7). The upload is judged by its contents, never its filename (§13.6),
// and only the sanitised geometry reaches the row.
export function createClipArt(
  payload: ClipArtCreateInput,
  csrfToken: string,
): Promise<AdminClipArt> {
  const form = new FormData();
  form.append("file", payload.file);
  form.append("name_ar", payload.name_ar);
  form.append("name_en", payload.name_en);
  form.append("category", payload.category);
  return apiFetch("/admin/configurator/clip-art", adminClipArtSchema, {
    method: "POST",
    headers: { [CSRF_HEADER]: csrfToken },
    body: form,
  });
}

export function updateClipArt(
  id: number,
  payload: ClipArtUpdateInput,
  csrfToken: string,
): Promise<AdminClipArt> {
  return apiFetch(
    `/admin/configurator/clip-art/${id}`,
    adminClipArtSchema,
    csrfJson("PATCH", csrfToken, payload),
  );
}

// Soft-delete (retire the mark). Never a hard delete: a saved design carries only a `clipArtId` and
// the server re-resolves this row's geometry on every quote, proof and print run (Rule 3), so a
// removed row would take a customer's placed mark with it.
export function deactivateClipArt(id: number, csrfToken: string): Promise<AdminClipArt> {
  return apiFetch(`/admin/configurator/clip-art/${id}`, adminClipArtSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

// --- Templates --------------------------------------------------------------
// §5.7's "pre-built stole designs a customer can load and edit — the fastest path to conversion".
//
// **Create names a source design, never a canvas** (Rule 3). Shop catalogue content must not carry
// client-supplied geometry, so the server reads the stole, method, canvas and thumbnail off a
// `Design` row it already holds and re-validates it before the template exists. The workflow is
// "design it in /configure, save, then promote it" — which is also why this input carries no
// geometry for a form to get wrong.
//
// Everything derived that way is fixed afterwards, the same split as clip art and fonts: update
// touches metadata only. Re-arting a template is a new template — a customer who loaded the old one
// holds a copy either way, so there is nothing to keep in step.

export const adminTemplateSchema = z.object({
  id: z.number().int(),
  name_ar: z.string(),
  name_en: z.string(),
  stole_base_id: z.number().int(),
  method: printMethodSchema,
  // The stored canvas. **A re-editing record, never a print file** (Rule 1) — the admin surface is
  // the only place it is even visible, and this screen does not render or export it; the §6
  // artefacts are rendered server-side at physical dimensions from the order's own frozen copy.
  canvas_json: z.record(z.string(), z.unknown()),
  // A stored URL, never base64 (§13.3); null until the source design had a thumbnail to copy.
  thumbnail_url: z.string().nullable(),
  category: z.string(),
  sort_order: z.number().int(),
  is_active: z.boolean(),
});

export const adminTemplateListSchema = z.array(adminTemplateSchema);

export type AdminTemplate = z.infer<typeof adminTemplateSchema>;

export type TemplateCreateInput = {
  // The source design. A UUID, because a `Design` is customer-facing (CONVENTIONS §3).
  design_id: string;
  name_ar: string;
  name_en: string;
  category: string;
  sort_order: number;
};

export type TemplateUpdateInput = Partial<{
  name_ar: string;
  name_en: string;
  category: string;
  sort_order: number;
  is_active: boolean;
}>;

export function listAdminTemplates(): Promise<AdminTemplate[]> {
  return apiFetch("/admin/configurator/templates", adminTemplateListSchema);
}

export function createTemplate(
  payload: TemplateCreateInput,
  csrfToken: string,
): Promise<AdminTemplate> {
  return apiFetch(
    "/admin/configurator/templates",
    adminTemplateSchema,
    csrfJson("POST", csrfToken, payload),
  );
}

export function updateTemplate(
  id: number,
  payload: TemplateUpdateInput,
  csrfToken: string,
): Promise<AdminTemplate> {
  return apiFetch(
    `/admin/configurator/templates/${id}`,
    adminTemplateSchema,
    csrfJson("PATCH", csrfToken, payload),
  );
}

// Soft-delete, like every other row here. A customer's design is a *copy*, so nothing points back
// at this row — but a retired template that reappeared on the next seed run, or that an admin could
// not bring back, would be a worse surprise than a flag.
export function deactivateTemplate(id: number, csrfToken: string): Promise<AdminTemplate> {
  return apiFetch(`/admin/configurator/templates/${id}`, adminTemplateSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}
