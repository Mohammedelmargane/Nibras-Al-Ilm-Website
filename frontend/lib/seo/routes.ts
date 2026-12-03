// Which storefront routes a crawler may have, and which it may not (§14). One list, read by both
// `app/sitemap.ts` and `app/robots.ts`, because a page that is in the sitemap *and* disallowed in
// robots.txt is the single most common way a site tells Google two different things about itself.
//
// Paths here are **locale-agnostic**: every page route is locale-prefixed
// (`localePrefix: "always"`), so both consumers expand these across `routing.locales` rather than
// naming `/ar/...` and `/en/...` twice.

/**
 * Indexable routes that exist regardless of catalogue content. The catalogue's own routes
 * (`/category/<slug>`, `/product/<slug>`) are walked from the database, not listed (Rule 4).
 *
 * `""` is the locale home page. `/configure` is the configurator — the thing this business exists
 * to sell, and worth being found on its own. `/orders/track` is §8's guest order lookup: it is a
 * form, it carries no order data until a customer submits one, and a customer who has lost the
 * link searches for it.
 */
export const INDEXABLE_STATIC_PATHS = ["", "/configure", "/orders/track"] as const;

/**
 * Locale-prefixed prefixes no crawler should follow.
 *
 * `/admin` is the §11 dashboard. `/cart` and `/checkout` are session state — every visitor gets a
 * different page and none of it is content. **`/proof` and `/class` are capability URLs**: the
 * token in the path *is* the credential (§13.8, and the reason `scrub_text` strips those two path
 * shapes out of logs and Sentry events). An indexed proof link is a customer's design served to
 * whoever searches for it. `/configure/class` is the same token behind the configurator.
 *
 * A new capability-in-the-URL route adds its prefix here as well as in the two scrubbers named in
 * CONVENTIONS §3 — the reason is the same one, one step further out.
 */
export const DISALLOWED_LOCALE_PREFIXES = [
  "/admin",
  "/cart",
  "/checkout",
  "/proof",
  "/class",
  "/configure/class",
] as const;

/**
 * Prefixes that are not locale-scoped. `/api` is this app's own route handlers (the §14
 * revalidation webhook lives there) — next-intl's middleware matcher excludes it for the same
 * reason it is excluded here: it is not a page.
 */
export const DISALLOWED_ROOT_PREFIXES = ["/api"] as const;
