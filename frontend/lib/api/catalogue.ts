import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { CATALOGUE_REVALIDATE_SECONDS, catalogueTags } from "../seo/tags";
import type { Locale } from "../../i18n/routing";

// Zod schemas mirroring the T5 Pydantic contract (backend/app/schemas/catalogue.py). The
// backend resolves bilingual *_ar/*_en pairs to a single locale-appropriate string, so these
// carry plain `name`/`description`, not the bilingual pair. Money fields are integer minor
// units (dirham) passed straight through — display-only hints, no client pricing math (Rule 2).

export const availabilitySchema = z.enum(["in_stock", "low_stock", "out_of_stock"]);
export type Availability = z.infer<typeof availabilitySchema>;

// The category tree is self-nesting; z.lazy with an explicit type keeps it typed.
export type CategoryNode = {
  id: number;
  slug: string;
  name: string;
  image_url: string | null;
  sort_order: number;
  children: CategoryNode[];
};

export const categoryNodeSchema: z.ZodType<CategoryNode> = z.lazy(() =>
  z.object({
    id: z.number(),
    slug: z.string(),
    name: z.string(),
    image_url: z.string().nullable(),
    sort_order: z.number(),
    children: z.array(categoryNodeSchema),
  }),
);

export const categoryTreeSchema = z.array(categoryNodeSchema);

export const categoryRefSchema = z.object({
  id: z.number(),
  slug: z.string(),
  name: z.string(),
});

export const productImageSchema = z.object({
  id: z.number(),
  url: z.string(),
  alt: z.string().nullable(),
  sort_order: z.number(),
});

// Variant as seen publicly: a derived availability band, never a raw stock count (SPEC §13).
export const publicVariantSchema = z.object({
  id: z.number(),
  sku: z.string(),
  attributes: z.record(z.string(), z.unknown()),
  price_delta: z.number().int(),
  availability: availabilitySchema,
});

export const priceTierSchema = z.object({
  id: z.number(),
  min_qty: z.number().int(),
  max_qty: z.number().int().nullable(),
  unit_price: z.number().int(),
});

export const productSummarySchema = z.object({
  id: z.number(),
  slug: z.string(),
  name: z.string(),
  type: z.string(),
  base_price: z.number().int(),
  images: z.array(productImageSchema),
});

export const productDetailSchema = z.object({
  id: z.number(),
  slug: z.string(),
  name: z.string(),
  description: z.string().nullable(),
  type: z.string(),
  base_price: z.number().int(),
  is_active: z.boolean(),
  meta_title: z.string().nullable(),
  meta_description: z.string().nullable(),
  category: categoryRefSchema,
  images: z.array(productImageSchema),
  variants: z.array(publicVariantSchema),
  price_tiers: z.array(priceTierSchema),
  locale: z.enum(["ar", "en"]),
});

export const productListResponseSchema = z.object({
  category: categoryRefSchema,
  locale: z.enum(["ar", "en"]),
  products: z.array(productSummarySchema),
});

export type CategoryRef = z.infer<typeof categoryRefSchema>;
export type ProductImage = z.infer<typeof productImageSchema>;
export type PublicVariant = z.infer<typeof publicVariantSchema>;
export type PriceTier = z.infer<typeof priceTierSchema>;
export type ProductSummary = z.infer<typeof productSummarySchema>;
export type ProductDetail = z.infer<typeof productDetailSchema>;
export type ProductListResponse = z.infer<typeof productListResponseSchema>;

// Typed fetchers for the T5 public read endpoints (all locale-parameterised, active-only).
//
// **These three are the only `lib/api` calls that may carry Next cache options, and that is a
// rule rather than an accident of what has been done so far** (§14, phase-7 T22). They are the
// public, cookie-free, identical-for-every-visitor GETs the backend router says are "inherently
// cacheable" (`backend/app/api/catalogue.py`). Putting `next: { revalidate }` on anything
// session-scoped — a cart, an order, `/auth/me` — would let Next serve one customer's response to
// the next visitor out of a shared server-side cache. Nothing in the type system stops that; this
// comment and the review are what stop it.
//
// The `next` key is inert in the browser, where these same fetchers run under TanStack Query, so
// there is still one code path per endpoint. `revalidate` is only the staleness backstop — the
// real mechanism is the tag, dropped by `app/api/revalidate` when the API reports an admin edit.

export function getCategories(locale: Locale): Promise<CategoryNode[]> {
  return apiFetch(`/catalogue/categories${queryString({ locale })}`, categoryTreeSchema, {
    next: { revalidate: CATALOGUE_REVALIDATE_SECONDS, tags: [catalogueTags.tree()] },
  });
}

export function getCategoryProducts(slug: string, locale: Locale): Promise<ProductListResponse> {
  return apiFetch(
    `/catalogue/categories/${encodeURIComponent(slug)}/products${queryString({ locale })}`,
    productListResponseSchema,
    {
      next: {
        revalidate: CATALOGUE_REVALIDATE_SECONDS,
        // The tree tag as well: a listing changes when the category itself is renamed or moved,
        // not only when its own products change.
        tags: [catalogueTags.category(slug), catalogueTags.tree()],
      },
    },
  );
}

export function getProduct(slug: string, locale: Locale): Promise<ProductDetail> {
  return apiFetch(
    `/catalogue/products/${encodeURIComponent(slug)}${queryString({ locale })}`,
    productDetailSchema,
    {
      next: {
        revalidate: CATALOGUE_REVALIDATE_SECONDS,
        tags: [catalogueTags.product(slug)],
      },
    },
  );
}
