import { HydrationBoundary, dehydrate } from "@tanstack/react-query";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { ProductList } from "../../../../../components/ProductList";
import { fetchOrNotFound } from "../../../../../lib/api/guard";
import { categoryProductsQuery } from "../../../../../lib/api/queries";
import { getServerQueryClient } from "../../../../../lib/api/server-query";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string; slug: string };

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
