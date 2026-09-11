import { describe, expect, it } from "vitest";

import { buildSitemapEntries } from "./sitemap";
import { DISALLOWED_LOCALE_PREFIXES, INDEXABLE_STATIC_PATHS } from "./routes";
import { routing } from "../../i18n/routing";

const BASE = "https://nibras.ly";

const CATALOGUE = {
  base: BASE,
  categories: [{ slug: "graduation" }, { slug: "signage" }],
  products: [{ slug: "stole-classic" }, { slug: "banner-3m" }],
};

describe("buildSitemapEntries", () => {
  it("emits one URL per locale per page", () => {
    const entries = buildSitemapEntries(CATALOGUE);
    const pages =
      INDEXABLE_STATIC_PATHS.length + CATALOGUE.categories.length + CATALOGUE.products.length;
    expect(entries).toHaveLength(pages * routing.locales.length);
  });

  it("gives every entry the full hreflang set, itself included", () => {
    const entries = buildSitemapEntries(CATALOGUE);
    for (const entry of entries) {
      const languages = entry.alternates?.languages ?? {};
      for (const locale of routing.locales) {
        expect(languages[locale]).toMatch(new RegExp(`^${BASE}/${locale}(/|$)`));
      }
      // Google's requirement: the entry must list itself among its own alternates.
      expect(Object.values(languages)).toContain(entry.url);
    }
  });

  it("points x-default at the default locale", () => {
    const home = buildSitemapEntries({ base: BASE, categories: [], products: [] })[0];
    expect(home.alternates?.languages?.["x-default"]).toBe(`${BASE}/${routing.defaultLocale}`);
  });

  it("produces absolute URLs for the catalogue", () => {
    const urls = buildSitemapEntries(CATALOGUE).map((e) => e.url);
    expect(urls).toContain(`${BASE}/ar/product/stole-classic`);
    expect(urls).toContain(`${BASE}/en/category/graduation`);
    for (const url of urls) {
      expect(url.startsWith(`${BASE}/`)).toBe(true);
    }
  });

  // A page listed in the sitemap and disallowed in robots.txt tells a crawler two different
  // things about the same URL. `/proof` and `/class` additionally carry a capability token in the
  // path, so an indexed one is a customer's design handed to whoever searches for it.
  it("lists nothing robots.txt disallows", () => {
    const urls = buildSitemapEntries(CATALOGUE).map((e) => e.url);
    for (const locale of routing.locales) {
      for (const prefix of DISALLOWED_LOCALE_PREFIXES) {
        expect(urls.some((url) => url.startsWith(`${BASE}/${locale}${prefix}`))).toBe(false);
      }
    }
  });

  it("still emits the static routes when the catalogue is empty", () => {
    // The degraded path `app/sitemap.ts` falls back to when the API is unreachable at build time.
    const entries = buildSitemapEntries({ base: BASE, categories: [], products: [] });
    expect(entries).toHaveLength(INDEXABLE_STATIC_PATHS.length * routing.locales.length);
    expect(entries.map((e) => e.url)).toContain(`${BASE}/ar/configure`);
  });

  it("lists a page once even when it arrives twice", () => {
    const entries = buildSitemapEntries({
      base: BASE,
      categories: [],
      products: [{ slug: "dup" }, { slug: "dup" }],
    });
    const urls = entries.map((e) => e.url).filter((url) => url.endsWith("/product/dup"));
    expect(urls).toHaveLength(routing.locales.length);
  });
});
