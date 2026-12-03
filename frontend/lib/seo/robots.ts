import type { MetadataRoute } from "next";

import { DISALLOWED_LOCALE_PREFIXES, DISALLOWED_ROOT_PREFIXES } from "./routes";
import { absoluteUrl, localePath } from "./urls";
import { routing } from "../../i18n/routing";

// Building `robots.txt` (§14). Pure, for the same reason the sitemap builder is: the failure mode
// here is silent (a crawlable admin panel looks exactly like a non-crawlable one) so it is tested
// rather than eyeballed.

/**
 * Allow everything except the session, capability and admin routes.
 *
 * **Every disallowed prefix is expanded across `routing.locales`.** Routes are locale-prefixed, so
 * `Disallow: /admin/` matches nothing at all — the real paths are `/ar/admin/…` and `/en/admin/…`.
 * Deriving the expansion from `routing.locales` rather than writing the two out is what stops a
 * third locale from shipping with its admin panel quietly crawlable.
 *
 * `robots.txt` is a crawl directive, never an access control — `/admin` is guarded server-side by
 * `require_role` on every route (CONVENTIONS §3), and the capability URLs are unguessable tokens.
 * This keeps them out of an index; it does not keep anyone out of them.
 */
export function buildRobots(base: string): MetadataRoute.Robots {
  const disallow = [
    ...DISALLOWED_ROOT_PREFIXES.map((prefix) => `${prefix}/`),
    ...routing.locales.flatMap((locale) =>
      DISALLOWED_LOCALE_PREFIXES.map((prefix) => `${localePath(locale, prefix)}/`),
    ),
  ];

  return {
    rules: [{ userAgent: "*", allow: "/", disallow }],
    sitemap: absoluteUrl("/sitemap.xml", base),
  };
}
