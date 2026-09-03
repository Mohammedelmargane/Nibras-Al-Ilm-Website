import { HydrationBoundary, dehydrate } from "@tanstack/react-query";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import { Suspense } from "react";

import { ProductDetailView } from "../../../../../components/ProductDetailView";
import { fetchOrNotFound } from "../../../../../lib/api/guard";
import { productQuery } from "../../../../../lib/api/queries";
import { getServerQueryClient } from "../../../../../lib/api/server-query";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string; slug: string };

// Minimal per-page metadata from the product (§14 / Q8). Reuses the request-cached query
// client, so this fetch is shared with the page render below. Errors fall back to no metadata.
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
    return {
      title: product.meta_title ?? product.name,
      description: product.meta_description ?? undefined,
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
  await fetchOrNotFound(() => queryClient.fetchQuery(productQuery(slug, locale)));

  return (
    <main className="p-6">
      <HydrationBoundary state={dehydrate(queryClient)}>
        <Suspense fallback={<p>{tCommon("loading")}</p>}>
          <ProductDetailView slug={slug} />
        </Suspense>
      </HydrationBoundary>
    </main>
  );
}
