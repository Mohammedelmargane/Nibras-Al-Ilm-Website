import { HydrationBoundary, dehydrate } from "@tanstack/react-query";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { CategoryBrowser } from "../../../components/CategoryBrowser";
import { categoriesQuery } from "../../../lib/api/queries";
import { getServerQueryClient } from "../../../lib/api/server-query";
import { isValidLocale } from "../../../i18n/routing";

// Rendered on demand (SSR): the category tree comes from the API, which need not be reachable
// at build time. Static/CDN caching of catalogue pages is deferred to Phase 7 (matches T5's
// "no Cache-Control yet" decision), where an invalidation story lands alongside admin edits.
export const dynamic = "force-dynamic";

export default async function HomePage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);

  const t = await getTranslations("Home");
  const tCommon = await getTranslations("Common");

  // Prefetch the category tree so the client component hydrates without a loading flash.
  const queryClient = getServerQueryClient();
  await queryClient.prefetchQuery(categoriesQuery(locale));

  return (
    <main className="p-6">
      <h1 className="mb-2 text-2xl font-bold">{t("title")}</h1>
      <p className="mb-6">{t("intro")}</p>
      <HydrationBoundary state={dehydrate(queryClient)}>
        <Suspense fallback={<p>{tCommon("loading")}</p>}>
          <CategoryBrowser />
        </Suspense>
      </HydrationBoundary>
    </main>
  );
}
