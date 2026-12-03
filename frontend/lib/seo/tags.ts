// Next.js data-cache tags for the public catalogue (§14), and the one place their string format is
// written.
//
// **The API never names a tag.** The §14 revalidation webhook
// (`app/api/revalidate/route.ts`) receives *slugs* — `{"products": [...], "categories": [...]}` —
// and this module turns them into tags. That is deliberate: a tag format shared as a literal
// between the Python and TypeScript tiers is a string two languages have to keep agreeing about
// with nothing checking, which is the drift `lib/arabic.ts` / `core/arabic.py` and
// `TOKEN_PATH_PARENTS` are each documented guards against (CONVENTIONS §3). Here it is avoidable
// outright, so it is avoided: the vocabulary lives on the side that calls `revalidateTag`.

/** Seconds a catalogue page may serve from cache with nothing invalidating it.
 *
 * A **backstop, not the mechanism.** Invalidation on admin edit is the mechanism (the webhook);
 * this is what bounds staleness when the webhook is switched off (the shipped default) or a
 * delivery fails. An hour is chosen against the failure it covers: a shop that edits a price and
 * sees the old one is confused for at most that long, without every crawler hit re-querying the
 * API. */
export const CATALOGUE_REVALIDATE_SECONDS = 3600;

export const catalogueTags = {
  /** The category tree — the home page's content, and the spine `sitemap.xml` walks. */
  tree: () => "catalogue:tree",
  /** One category's product listing. */
  category: (slug: string) => `catalogue:category:${slug}`,
  /** One product's detail page. */
  product: (slug: string) => `catalogue:product:${slug}`,
} as const;

/** The webhook body, once validated. Both lists are present but either may be empty, so the API
 *  can send only what it touched. The Zod schema that produces this lives at the route handler
 *  (`app/api/revalidate/route.ts`) rather than here, so this module stays a pure string vocabulary
 *  that `lib/api/catalogue.ts` — and therefore the browser bundle — can import for free. */
export type RevalidationRequest = { products: string[]; categories: string[] };

/**
 * Slugs → the tags to drop, de-duplicated and stable-ordered.
 *
 * A product edit always drops `tree()` as well: `sitemap.xml` is built from the tree walk, so a
 * new or renamed product that did not invalidate it would stay missing from the sitemap for the
 * full backstop hour — the one cache entry whose staleness §14 actually cares about.
 */
export function tagsForRevalidation({ products, categories }: RevalidationRequest): string[] {
  const tags = new Set<string>([catalogueTags.tree()]);
  for (const slug of products) tags.add(catalogueTags.product(slug));
  for (const slug of categories) tags.add(catalogueTags.category(slug));
  return [...tags];
}
