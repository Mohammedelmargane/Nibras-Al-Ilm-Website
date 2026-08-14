import { queryOptions } from "@tanstack/react-query";

import { getAdminProduct, listAdminProducts } from "./admin";
import { getMe } from "./auth";
import { getCategories, getCategoryProducts, getProduct } from "./catalogue";
import type { Locale } from "../../i18n/routing";

// Query-option factories shared between server prefetch (`getQueryClient().prefetchQuery` /
// `fetchQuery`) and client `useSuspenseQuery`, so keys and fetchers can never drift. Keys are
// locale-scoped — switching locale is a distinct cache entry with re-resolved content.
export function categoriesQuery(locale: Locale) {
  return queryOptions({
    queryKey: ["categories", locale] as const,
    queryFn: () => getCategories(locale),
  });
}

export function categoryProductsQuery(slug: string, locale: Locale) {
  return queryOptions({
    queryKey: ["category-products", slug, locale] as const,
    queryFn: () => getCategoryProducts(slug, locale),
  });
}

export function productQuery(slug: string, locale: Locale) {
  return queryOptions({
    queryKey: ["product", slug, locale] as const,
    queryFn: () => getProduct(slug, locale),
  });
}

// --- Admin (client-side; auth-gated, not locale-scoped) ---------------------
// The current session — its csrf_token is the single source for mutation headers. Not retried
// (a 401 means "no session", not a transient error); useAuth reads this.
export function meQuery() {
  return queryOptions({
    queryKey: ["me"] as const,
    queryFn: getMe,
    retry: false,
  });
}

// The admin product list is bilingual passthrough (both locales), so the key is locale-agnostic.
export function adminProductsQuery() {
  return queryOptions({
    queryKey: ["admin-products"] as const,
    queryFn: listAdminProducts,
  });
}

export function adminProductQuery(id: number) {
  return queryOptions({
    queryKey: ["admin-product", id] as const,
    queryFn: () => getAdminProduct(id),
  });
}
