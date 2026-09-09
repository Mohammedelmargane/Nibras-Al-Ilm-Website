import { z } from "zod";

import { apiFetch } from "./client";
import { CSRF_HEADER, csrfJson } from "./auth";

// Zod schemas mirroring the T6 admin contract (backend/app/schemas/admin_catalogue.py). Unlike
// the public catalogue schema this is a bilingual passthrough (both *_ar and *_en), exposes
// is_active + raw variant stock, and includes inactive products — the raw rows an edit form
// needs. Money fields are integer minor units (dirham) passed straight through; no client
// pricing math (Rule 2).

// Structural product-type enum, mirrored from the ProductType StrEnum. Not business data
// (Rule 4 governs colours/methods/prices) — a fixed domain the API validates.
export const productTypeSchema = z.enum(["standard", "upload", "configurable"]);
export type ProductType = z.infer<typeof productTypeSchema>;

export const adminImageSchema = z.object({
  id: z.number(),
  url: z.string(),
  alt_ar: z.string().nullable(),
  alt_en: z.string().nullable(),
  sort_order: z.number(),
});

export const adminVariantSchema = z.object({
  id: z.number(),
  sku: z.string(),
  attributes: z.record(z.string(), z.unknown()),
  price_delta: z.number().int(),
  stock_qty: z.number().int(),
});

export const adminPriceTierSchema = z.object({
  id: z.number(),
  min_qty: z.number().int(),
  max_qty: z.number().int().nullable(),
  unit_price: z.number().int(),
});

export const adminProductSchema = z.object({
  id: z.number(),
  category_id: z.number(),
  slug: z.string(),
  name_ar: z.string(),
  name_en: z.string(),
  description_ar: z.string().nullable(),
  description_en: z.string().nullable(),
  type: productTypeSchema,
  base_price: z.number().int(),
  is_active: z.boolean(),
  meta_title_ar: z.string().nullable(),
  meta_title_en: z.string().nullable(),
  meta_description_ar: z.string().nullable(),
  meta_description_en: z.string().nullable(),
  images: z.array(adminImageSchema),
  variants: z.array(adminVariantSchema),
  price_tiers: z.array(adminPriceTierSchema),
});

export const adminProductListItemSchema = z.object({
  id: z.number(),
  category_id: z.number(),
  slug: z.string(),
  name_ar: z.string(),
  name_en: z.string(),
  type: productTypeSchema,
  base_price: z.number().int(),
  is_active: z.boolean(),
});

export const adminProductListSchema = z.array(adminProductListItemSchema);
export const adminPriceTierListSchema = z.array(adminPriceTierSchema);

export type AdminImage = z.infer<typeof adminImageSchema>;
export type AdminVariant = z.infer<typeof adminVariantSchema>;
export type AdminPriceTier = z.infer<typeof adminPriceTierSchema>;
export type AdminProduct = z.infer<typeof adminProductSchema>;
export type AdminProductListItem = z.infer<typeof adminProductListItemSchema>;

// Request bodies. Create requires the core fields; update is partial (only sent fields applied,
// matching the backend's exclude_unset PATCH). Money is integer dirham.
export type ProductCreateInput = {
  category_id: number;
  slug: string;
  name_ar: string;
  name_en: string;
  description_ar?: string | null;
  description_en?: string | null;
  type: ProductType;
  base_price: number;
  is_active: boolean;
  meta_title_ar?: string | null;
  meta_title_en?: string | null;
  meta_description_ar?: string | null;
  meta_description_en?: string | null;
};

export type ProductUpdateInput = Partial<ProductCreateInput>;

export type PriceTierInput = {
  min_qty: number;
  max_qty: number | null;
  unit_price: number;
};

// A variant's writable fields. `attributes` is free-form JSONB and is **replaced whole** by the
// API (`setattr`, not a merge), which is what `lib/admin/variant-attributes` is written to survive.
// `price_delta` is signed minor units; `stock_qty` is the raw count the storefront bands into an
// availability label — the band is derived server-side and never sent back up.
export type VariantCreateInput = {
  sku: string;
  attributes: Record<string, unknown>;
  price_delta: number;
  stock_qty: number;
};

// PATCH is partial server-side (`model_dump(exclude_unset=True)`), so an omitted field survives
// untouched. The editor sends the whole set anyway — it is one form over one row — but the type
// stays partial so it mirrors the contract rather than the caller.
export type VariantUpdateInput = Partial<VariantCreateInput>;

export function listAdminProducts(): Promise<AdminProductListItem[]> {
  return apiFetch("/admin/products", adminProductListSchema);
}

export function getAdminProduct(id: number): Promise<AdminProduct> {
  return apiFetch(`/admin/products/${id}`, adminProductSchema);
}

export function createProduct(
  payload: ProductCreateInput,
  csrfToken: string,
): Promise<AdminProduct> {
  return apiFetch("/admin/products", adminProductSchema, csrfJson("POST", csrfToken, payload));
}

export function updateProduct(
  id: number,
  payload: ProductUpdateInput,
  csrfToken: string,
): Promise<AdminProduct> {
  return apiFetch(
    `/admin/products/${id}`,
    adminProductSchema,
    csrfJson("PATCH", csrfToken, payload),
  );
}

// Soft-delete (deactivate); returns the updated product.
export function deactivateProduct(id: number, csrfToken: string): Promise<AdminProduct> {
  return apiFetch(`/admin/products/${id}`, adminProductSchema, {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

// Replace the whole tier ladder (the backend validates it as a unit → 422 on an invalid ladder).
export function replacePriceTiers(
  id: number,
  tiers: PriceTierInput[],
  csrfToken: string,
): Promise<AdminPriceTier[]> {
  return apiFetch(
    `/admin/products/${id}/price-tiers`,
    adminPriceTierListSchema,
    csrfJson("PUT", csrfToken, { tiers }),
  );
}

// Variants (SPEC §3, §11). Unlike the tier ladder these are addressed one row at a time — a
// variant is a sellable thing with its own SKU, its own stock and, once sold, order lines that
// reference it, so "replace the whole set" would be the wrong verb.
export function createVariant(
  productId: number,
  payload: VariantCreateInput,
  csrfToken: string,
): Promise<AdminVariant> {
  return apiFetch(
    `/admin/products/${productId}/variants`,
    adminVariantSchema,
    csrfJson("POST", csrfToken, payload),
  );
}

export function updateVariant(
  productId: number,
  variantId: number,
  payload: VariantUpdateInput,
  csrfToken: string,
): Promise<AdminVariant> {
  return apiFetch(
    `/admin/products/${productId}/variants/${variantId}`,
    adminVariantSchema,
    csrfJson("PATCH", csrfToken, payload),
  );
}

// A **hard** delete, unlike a product's DELETE (which deactivates) — `ProductVariant` carries no
// `is_active` column. The row is gone: `cart_item.product_variant_id` cascades, so a line holding
// it disappears from that shopper's cart. Placed orders are unaffected — `OrderItem` keeps a
// no-FK reporting reference beside a frozen snapshot, exactly so order history survives this.
// The caller confirms before calling (see `components/admin/VariantEditor`).
export function deleteVariant(
  productId: number,
  variantId: number,
  csrfToken: string,
): Promise<unknown> {
  return apiFetch(`/admin/products/${productId}/variants/${variantId}`, z.unknown(), {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}

// Multipart upload. The browser sets the multipart Content-Type + boundary, so we send only the
// CSRF header; the bytes are magic-byte validated + stored server-side, URL persisted (§13.3/6).
export function uploadImage(
  productId: number,
  file: File,
  csrfToken: string,
): Promise<AdminImage> {
  const form = new FormData();
  form.append("file", file);
  return apiFetch(`/admin/products/${productId}/images`, adminImageSchema, {
    method: "POST",
    headers: { [CSRF_HEADER]: csrfToken },
    body: form,
  });
}

export function deleteImage(
  productId: number,
  imageId: number,
  csrfToken: string,
): Promise<unknown> {
  return apiFetch(`/admin/products/${productId}/images/${imageId}`, z.unknown(), {
    method: "DELETE",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}
