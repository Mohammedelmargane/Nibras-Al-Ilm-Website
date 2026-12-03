import type { MetadataRoute } from "next";

import { INDEXABLE_STATIC_PATHS } from "./routes";
import { absoluteUrl, localeAlternates, localePath } from "./urls";
import { routing } from "../../i18n/routing";

// Building `sitemap.xml` (§14). Pure: slugs in, entries out — `app/sitemap.ts` does the fetching
// and this does the shaping, so the part that can be wrong is the part that is tested.

/** Just enough of a catalogue row to place it in the sitemap. */
export type SitemapSlug = { slug: string };

export type SitemapInput = {
  /** Site origin, no trailing slash (`siteUrl()`). */
  base: string;
  categories: readonly SitemapSlug[];
  products: readonly SitemapSlug[];
};

/**
 * Every indexable URL, **one entry per locale per page**, each carrying the full `hreflang` set
 * including itself.
 *
 * That duplication is the spec, not an oversight: Google's requirement is that each URL in an
 * alternate set appears in the sitemap and that each entry lists every alternate *and itself*. A
 * single entry per page with an alternates map is the common shorthand and is a half-declaration
 * — `/en/product/x` would never appear as a URL of its own.
 *
 * Slugs are locale-independent (one `slug` column on `Product` / `Category`), so the catalogue is
 * walked once and expanded across `routing.locales` here.
 *
 * No `lastModified`: the public `ProductSummary` contract carries no timestamp, and inventing one
 * — `new Date()` on every request — would tell crawlers the whole catalogue changes continuously,
 * which is worse than saying nothing. No `priority`/`changeFrequency` either; Google has stated it
 * ignores both, and numbers nobody reads are numbers that go stale unnoticed.
 */
export function buildSitemapEntries({
  base,
  categories,
  products,
}: SitemapInput): MetadataRoute.Sitemap {
  const paths = [
    ...INDEXABLE_STATIC_PATHS,
    ...categories.map((category) => `/category/${category.slug}`),
    ...products.map((product) => `/product/${product.slug}`),
  ];

  // De-duplicated: a product reachable through two categories is still one page.
  const seen = new Set<string>();
  const entries: MetadataRoute.Sitemap = [];
  for (const path of paths) {
    if (seen.has(path)) continue;
    seen.add(path);
    const languages = localeAlternates(path, base);
    for (const locale of routing.locales) {
      entries.push({
        url: absoluteUrl(localePath(locale, path), base),
        alternates: { languages },
      });
    }
  }
  return entries;
}
