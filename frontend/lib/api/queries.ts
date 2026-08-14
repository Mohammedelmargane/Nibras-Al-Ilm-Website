import { queryOptions } from "@tanstack/react-query";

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
