import type { MetadataRoute } from "next";

import { categoriesQuery, categoryProductsQuery } from "../lib/api/queries";
import { getServerQueryClient } from "../lib/api/server-query";
import type { CategoryNode } from "../lib/api/catalogue";
import { buildSitemapEntries, type SitemapSlug } from "../lib/seo/sitemap";
import { siteUrl } from "../lib/seo/urls";
import { routing } from "../i18n/routing";

// `/sitemap.xml` (§14). Walked from the catalogue rather than written down (Rule 4): the shop adds
// a product in the admin and it is in the sitemap, with no deploy and no list to forget to update.
//
// Cached on the same terms as the catalogue pages, and for the same reason — its fetches carry the
// `catalogue:*` tags, so an admin edit invalidates this document along with the page it changed.
// The literal is required: Next statically analyses this export at build time and rejects
// an imported identifier ("Unknown identifier ... at revalidate"). It must stay equal to
// `CATALOGUE_REVALIDATE_SECONDS` in `lib/seo/tags.ts`, and `lib/seo/revalidate-config.test.ts`
// reads these files and fails if it does not.
export const revalidate = 3600;

// Slugs are locale-independent (one `slug` column on `Product`/`Category`), so the catalogue is
// walked once, in the default locale, and both locales' URLs come out of the builder.
const WALK_LOCALE = routing.defaultLocale;

function flatten(nodes: readonly CategoryNode[]): CategoryNode[] {
  return nodes.flatMap((node) => [node, ...flatten(node.children)]);
}

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const base = siteUrl();

  let categories: SitemapSlug[] = [];
  let products: SitemapSlug[] = [];
  try {
    const queryClient = getServerQueryClient();
    const tree = flatten(await queryClient.fetchQuery(categoriesQuery(WALK_LOCALE)));
    categories = tree.map((node) => ({ slug: node.slug }));

    const listings = await Promise.all(
      tree.map((node) => queryClient.fetchQuery(categoryProductsQuery(node.slug, WALK_LOCALE))),
    );
    products = listings.flatMap((listing) => listing.products.map((p) => ({ slug: p.slug })));
  } catch (error) {
    // **A sitemap is not worth failing a build over.** `next build` renders this route, and the
    // Phase-1 property that a clean build needs no running API (BUILD_STATE, T9 decisions) is
    // deliberate — it is what lets the frontend be built on a host where the API is not up yet.
    // So an unreachable API degrades to the static routes, loudly, and the next revalidation with
    // the API up fills in the catalogue.
    console.error("sitemap: catalogue unavailable, emitting static routes only", error);
  }

  return buildSitemapEntries({ base, categories, products });
}
