import { expect, test, type Page } from "@playwright/test";

import { signInAsAdmin } from "./fixtures/admin";
import { getApiJson } from "./fixtures/api";
import { t } from "./fixtures/messages";
import { BASE_URL } from "../playwright.config";

// **§14's SEO surfaces and the cache behind them** (phase-7 T22), walked in a real browser against
// a real production build — which is the only place any of this exists. `next build` is what turns
// `sitemap.ts` into `/sitemap.xml`, `generateMetadata` into `<meta>` tags and `revalidate` into a
// cached page; none of it is observable from `next dev`, a unit test or a code review.
//
// The pure shaping — hreflang sets, robots expansion, the JSON-LD document — is asserted off-DOM in
// `lib/seo/*.test.ts`. What is asserted **here** is the three things only the running server can
// answer:
//
//  1. the routes are served at all, and carry both locales;
//  2. a product page is **genuinely served from cache** — `x-nextjs-cache: HIT`, which is the
//     §14 "statically cacheable" clause stated as a measurement rather than an intention;
//  3. an admin edit still reaches the shop, because the API drops the tag on its way out.
//
// Point 3 is the whole reason the invalidation exists, and it is asserted end to end here — the
// API posts the webhook itself, with the secret `make test-e2e` gave both tiers. Nothing in this
// spec calls `/api/revalidate` by hand; if it had to, the feature would not be working.
//
// Rule 4: no seeded product, category or slug is named — whichever product the catalogue offers
// first is the one this walks.

const LOCALE = "ar";

type AdminProductListItem = { id: number; slug: string; is_active: boolean };
type CategoryNode = { slug: string; children: CategoryNode[] };
type ProductSummary = { slug: string };
type CategoryListing = { products: ProductSummary[] };

/** The first active product the public catalogue offers, as a slug. */
async function firstPublicProduct(page: Page): Promise<string> {
  const tree = await getApiJson<CategoryNode[]>(page, `/catalogue/categories?locale=${LOCALE}`);
  const flat = (nodes: CategoryNode[]): CategoryNode[] =>
    nodes.flatMap((node) => [node, ...flat(node.children)]);
  for (const category of flat(tree)) {
    const listing = await getApiJson<CategoryListing>(
      page,
      `/catalogue/categories/${category.slug}/products?locale=${LOCALE}`,
    );
    if (listing.products.length > 0) {
      return listing.products[0].slug;
    }
  }
  throw new Error("e2e: the seeded catalogue offers no product to walk");
}

test.describe("§14 SEO surfaces", () => {
  test("sitemap.xml carries every locale with its hreflang set", async ({ page }) => {
    const slug = await firstPublicProduct(page);
    const response = await page.request.get(`${BASE_URL}/sitemap.xml`);
    expect(response.ok()).toBe(true);
    const xml = await response.text();

    // Both locales, as URLs of their own — not one URL with an alternates map, which declares
    // only half the set (see `lib/seo/sitemap.ts`).
    expect(xml).toContain(`<loc>${BASE_URL}/ar/product/${slug}</loc>`);
    expect(xml).toContain(`<loc>${BASE_URL}/en/product/${slug}</loc>`);
    expect(xml).toContain('hreflang="ar"');
    expect(xml).toContain('hreflang="en"');
    expect(xml).toContain('hreflang="x-default"');

    // Nothing a crawler is told to stay out of.
    expect(xml).not.toContain("/admin");
    expect(xml).not.toContain("/checkout");
    expect(xml).not.toContain("/proof/");
  });

  test("robots.txt disallows the protected routes under both locales", async ({ page }) => {
    const response = await page.request.get(`${BASE_URL}/robots.txt`);
    expect(response.ok()).toBe(true);
    const body = await response.text();

    for (const locale of ["ar", "en"]) {
      expect(body).toContain(`Disallow: /${locale}/admin/`);
      expect(body).toContain(`Disallow: /${locale}/checkout/`);
      // The capability URLs: an indexed one is a customer's design served to whoever finds it.
      expect(body).toContain(`Disallow: /${locale}/proof/`);
      expect(body).toContain(`Disallow: /${locale}/class/`);
    }
    expect(body).toContain(`Sitemap: ${BASE_URL}/sitemap.xml`);
  });

  test("a product page carries its JSON-LD, canonical and Open Graph tags", async ({ page }) => {
    const slug = await firstPublicProduct(page);
    await page.goto(`/${LOCALE}/product/${slug}`);

    const heading = page.getByRole("heading", { level: 1 });
    await expect(heading).toBeVisible();
    const name = (await heading.textContent())?.trim();

    const jsonLd = await page.locator('script[type="application/ld+json"]').first().textContent();
    const document = JSON.parse(jsonLd ?? "{}");
    expect(document["@type"]).toBe("Product");
    // The structured data and the visible page are built from the same row, so they agree — the
    // thing Google actually penalises is when they do not.
    expect(document.name).toBe(name);
    expect(document.url).toBe(`${BASE_URL}/${LOCALE}/product/${slug}`);
    // A plain decimal, not a formatted price (see `formatMoneyDecimal`).
    expect(document.offers.price).toMatch(/^\d+(\.\d+)?$/);

    await expect(page.locator('link[rel="canonical"]')).toHaveAttribute(
      "href",
      `${BASE_URL}/${LOCALE}/product/${slug}`,
    );
    await expect(page.locator('link[hreflang="en"]')).toHaveAttribute(
      "href",
      `${BASE_URL}/en/product/${slug}`,
    );
    await expect(page.locator('meta[property="og:title"]')).toHaveAttribute("content", /.+/);
    await expect(page.locator('meta[property="og:url"]')).toHaveAttribute(
      "content",
      `${BASE_URL}/${LOCALE}/product/${slug}`,
    );
    await expect(page.locator('meta[property="og:locale"]')).toHaveAttribute("content", "ar_LY");
  });
});

test.describe("§14 catalogue caching", () => {
  test("the endpoint refuses a request that does not carry the secret", async ({ page }) => {
    const response = await page.request.post(`${BASE_URL}/api/revalidate`, {
      data: { products: ["anything"], categories: [] },
    });
    expect(response.status()).toBe(401);
  });

  test("a product page is served from cache, and an admin edit still reaches the shop", async ({
    page,
  }) => {
    const slug = await firstPublicProduct(page);
    const url = `/${LOCALE}/product/${slug}`;

    // Populate the cache and record what is in it.
    await page.goto(url);
    const heading = page.getByRole("heading", { level: 1 });
    const before = (await heading.textContent())?.trim() ?? "";

    // §14's "statically cacheable", measured. This is not decoration: the catalogue pages answered
    // `Cache-Control: no-store` right up until the middleware's locale cookie was switched off and
    // the `[slug]` routes were given a (deliberately empty) `generateStaticParams`. Both are the
    // kind of thing a later refactor removes as dead weight, and nothing in the build output would
    // say it had happened.
    const cached = await page.request.get(`${BASE_URL}${url}`);
    expect(cached.headers()["x-nextjs-cache"]).toBe("HIT");
    expect(cached.headers()["cache-control"]).toContain("s-maxage=");

    // Edit the name through the §11 admin form — the flow the verify clause names.
    await signInAsAdmin(page, LOCALE);
    const products = await getApiJson<AdminProductListItem[]>(page, "/admin/products");
    const row = products.find((p) => p.slug === slug);
    expect(row, `e2e: ${slug} is not in the admin list`).toBeDefined();

    const after = `${before} ✎${Date.now()}`;
    await page.goto(`/${LOCALE}/admin/products/${row!.id}`);
    const field = page.getByLabel(t(LOCALE, "Admin.nameAr"));
    await expect(field).toHaveValue(before);
    await field.fill(after);
    await page.getByRole("button", { name: t(LOCALE, "Admin.saveChanges") }).click();
    await expect(field).toHaveValue(after);

    // No manual invalidation: the save itself made the API post the webhook. Without it this page
    // would keep serving `before` for the full hour-long backstop — which is exactly what a cached
    // catalogue costs if nobody closes the loop.
    //
    // **Re-read rather than read once**, because a dropped tag is not instantly a new page: the
    // entry is served `stale-while-revalidate` while Next regenerates it, so the first load after
    // an edit can still be the old one. That is the real behaviour of the thing being built, and a
    // single `goto` would assert a stricter promise than §14 makes.
    await expect(async () => {
      await page.goto(url);
      await expect(heading).toHaveText(after, { timeout: 2_000 });
    }).toPass({ timeout: 20_000 });
  });
});
