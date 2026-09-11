import { routing, type Locale } from "../../i18n/routing";

// Absolute-URL construction for every §14 surface: `sitemap.xml`, `robots.txt`, `metadataBase`,
// the per-page canonical and the JSON-LD `url`. All of them need the site's own public origin,
// and none of them may guess it from a request header — a crawler that is handed
// `http://127.0.0.1:3000/...` indexes nothing.
//
// **`SITE_URL` is deliberately NOT a `NEXT_PUBLIC_` var.** Nothing in the browser bundle needs it
// (every consumer here runs on the server), and the distinction is load-bearing rather than
// stylistic: a `NEXT_PUBLIC_` value is inlined by `next build`, so changing it means a rebuild —
// the trap `frontend/.env.example` opens with. This one is read at runtime, so an operator who
// moves the site to its real domain edits `.env.production` and restarts.
const DEFAULT_SITE_URL = "http://localhost:3000";

/** The site origin, no trailing slash. */
export function siteUrl(): string {
  const raw = process.env.SITE_URL?.trim();
  return (raw && raw.length > 0 ? raw : DEFAULT_SITE_URL).replace(/\/+$/, "");
}

/**
 * A locale-prefixed path. `localePrefix: "always"` (i18n/routing.ts) means **every** page route
 * carries one, so a path built without it is a 404 in the sitemap.
 */
export function localePath(locale: Locale, path = ""): string {
  if (path === "" || path === "/") return `/${locale}`;
  return `/${locale}${path.startsWith("/") ? path : `/${path}`}`;
}

/** `base` + a root-relative path. */
export function absoluteUrl(path: string, base: string): string {
  return `${base.replace(/\/+$/, "")}${path.startsWith("/") ? path : `/${path}`}`;
}

/**
 * Resolve a URL that may already be absolute. Catalogue image URLs come from the storage backend
 * and are absolute today (`LocalStorageBackend._unsigned_url` prefixes `STORAGE_LOCAL_BASE_URL`),
 * but `ProductImage.url` is a plain `str` in the contract with nothing enforcing that — and a
 * relative `og:image` is silently dropped by every scraper. Resolving defensively costs nothing.
 */
export function toAbsolute(url: string, base: string): string {
  return /^[a-z][a-z0-9+.-]*:/i.test(url) || url.startsWith("//") ? url : absoluteUrl(url, base);
}

/**
 * The `hreflang` map for one locale-agnostic path (`"/product/x"`, `""` for the home page):
 * every locale plus `x-default`, which points at the default locale because that is where `/`
 * lands a visitor whose `Accept-Language` matches nothing (next-intl middleware, SPEC §12).
 *
 * Built from `routing.locales`, never a written list — adding a third locale must not need an
 * edit here to stay correct.
 */
export function localeAlternates(path: string, base: string): Record<string, string> {
  const languages: Record<string, string> = {};
  for (const locale of routing.locales) {
    languages[locale] = absoluteUrl(localePath(locale, path), base);
  }
  languages["x-default"] = absoluteUrl(localePath(routing.defaultLocale, path), base);
  return languages;
}
