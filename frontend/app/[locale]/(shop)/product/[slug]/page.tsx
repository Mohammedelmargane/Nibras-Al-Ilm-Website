import { HydrationBoundary, dehydrate } from "@tanstack/react-query";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import { Suspense } from "react";

import { ProductDetailView } from "../../../../../components/ProductDetailView";
import { JsonLd } from "../../../../../components/seo/JsonLd";
import { fetchOrNotFound } from "../../../../../lib/api/guard";
import { productQuery } from "../../../../../lib/api/queries";
import { getServerQueryClient } from "../../../../../lib/api/server-query";
import { buildProductJsonLd } from "../../../../../lib/seo/product-jsonld";
import {
  absoluteUrl,
  localeAlternates,
  localePath,
  siteUrl,
  toAbsolute,
} from "../../../../../lib/seo/urls";
import { isValidLocale, openGraphLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string; slug: string };

// Cached, not static: no `generateStaticParams`, so a slug is rendered on first request and then
// served from cache until an admin edit drops `catalogue:product:<slug>` (§14, phase-7 T22). That
// keeps the Phase-1 property that `next build` needs no running API.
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

// Full §14 metadata for the page a customer actually arrives on from a search result: canonical,
// `hreflang` for the other locale, and the Open Graph tags that decide what a WhatsApp or Facebook
// share looks like — which in this market is how most links travel.
//
// Reuses the request-cached query client, so this fetch is shared with the page render below.
// Errors fall back to the inherited site metadata rather than throwing: a product that 404s should
// render the not-found page, which is the render's job, not this one's.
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
    const product = await getServerQueryClient().fetchQuery(productQuery(slug, locale));
    const base = siteUrl();
    const path = `/product/${slug}`;
    const url = absoluteUrl(localePath(locale, path), base);
    const title = product.meta_title ?? product.name;
    const description = product.meta_description ?? product.description ?? undefined;
    const image = product.images[0];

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
        images: image
          ? [{ url: toAbsolute(image.url, base), alt: image.alt ?? product.name }]
          : undefined,
      },
      // Upgraded from the layout's `summary` only when there is an image to fill it.
      twitter: { card: image ? "summary_large_image" : "summary", title, description },
    };
  } catch {
    return {};
  }
}

export default async function ProductPage({ params }: { params: Promise<PageParams> }) {
  const { locale, slug } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);

  const tCommon = await getTranslations("Common");

  const queryClient = getServerQueryClient();
  const product = await fetchOrNotFound(() => queryClient.fetchQuery(productQuery(slug, locale)));

  const base = siteUrl();

  return (
    <main className="p-6">
      {/* §14's JSON-LD `Product`. Rendered server-side from the same row the page renders, so the
          structured data and the visible page can never disagree — the thing Google penalises. */}
      <JsonLd
        document={buildProductJsonLd({
          product,
          base,
          url: absoluteUrl(localePath(locale, `/product/${slug}`), base),
        })}
      />
      <HydrationBoundary state={dehydrate(queryClient)}>
        <Suspense fallback={<p>{tCommon("loading")}</p>}>
          <ProductDetailView slug={slug} />
        </Suspense>
      </HydrationBoundary>
    </main>
  );
}
