import { HydrationBoundary, dehydrate } from "@tanstack/react-query";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import { Suspense } from "react";

import { ProductList } from "../../../../../components/ProductList";
import { fetchOrNotFound } from "../../../../../lib/api/guard";
import { categoryProductsQuery } from "../../../../../lib/api/queries";
import { getServerQueryClient } from "../../../../../lib/api/server-query";
import { absoluteUrl, localeAlternates, localePath, siteUrl } from "../../../../../lib/seo/urls";
import { isValidLocale, openGraphLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string; slug: string };

// Same caching terms as the product page: rendered on first request, then served from cache until
// `catalogue:category:<slug>` is dropped (§14, phase-7 T22).
// The literal is required: Next statically analyses this export at build time and rejects
// an imported identifier ("Unknown identifier ... at revalidate"). It must stay equal to
// `CATALOGUE_REVALIDATE_SECONDS` in `lib/seo/tags.ts`, and `lib/seo/revalidate-config.test.ts`
// reads these files and fails if it does not.
export const revalidate = 3600;

// **Empty on purpose, and required.** Next only caches a dynamic segment's renders when the
// segment declares `generateStaticParams` at all; without it the route is dynamic and answers
// `Cache-Control: no-store` however its `revalidate` is set. Returning `[]` asks for the exact
// behaviour §14 wants and Phase 1 decided: **nothing is prerendered at build**, so a clean
// `next build` still needs no running API, and each slug is rendered once on first request and
// served from cache after that (`dynamicParams` defaults to true).
export async function generateStaticParams() {
  return [];
}

// §14 says "product **and category** pages" — a category is a landing page for a whole line of
// work ("graduation stoles"), which is the query a customer actually types, so it gets the same
// canonical / `hreflang` / Open Graph treatment. Title and description come from the category's
// own name via the `Category` message namespace (no literals, CONVENTIONS §4).
export async function generateMetadata({
  params,
}: {
  params: Promise<PageParams>;
}): Promise<Metadata> {
  const { locale, slug } = await params;
  if (!isValidLocale(locale)) {
    return {};
  }
  try {
    const listing = await getServerQueryClient().fetchQuery(categoryProductsQuery(slug, locale));
    const t = await getTranslations({ locale, namespace: "Category" });
    const base = siteUrl();
    const path = `/category/${slug}`;
    const url = absoluteUrl(localePath(locale, path), base);
    const title = listing.category.name;
    const description = t("metaDescription", { category: listing.category.name });

    return {
      title,
      description,
      alternates: { canonical: url, languages: localeAlternates(path, base) },
      openGraph: {
        type: "website",
        title,
        description,
        url,
        locale: openGraphLocale(locale),
      },
    };
  } catch {
    return {};
  }
}

export default async function CategoryPage({ params }: { params: Promise<PageParams> }) {
  const { locale, slug } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);

  const tCommon = await getTranslations("Common");

  // fetchQuery throws on a 404 → not-found; on success it also populates the cache to hydrate.
  const queryClient = getServerQueryClient();
  await fetchOrNotFound(() => queryClient.fetchQuery(categoryProductsQuery(slug, locale)));

  return (
    <main className="p-6">
      <HydrationBoundary state={dehydrate(queryClient)}>
        <Suspense fallback={<p>{tCommon("loading")}</p>}>
          <ProductList slug={slug} />
        </Suspense>
      </HydrationBoundary>
    </main>
  );
}
