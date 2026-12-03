import { HydrationBoundary, dehydrate } from "@tanstack/react-query";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { CategoryBrowser } from "../../../components/CategoryBrowser";
import { categoriesQuery } from "../../../lib/api/queries";
import { getServerQueryClient } from "../../../lib/api/server-query";
import { isValidLocale } from "../../../i18n/routing";

// Rendered on demand and then **cached** (§14, phase-7 T22 — this is the deferral this comment
// used to name). Still no `generateStaticParams`: the category tree comes from the API, which need
// not be reachable at build time, so the first request renders it and the rest are served from
// cache. `revalidate` is only the staleness backstop; the tree fetch carries `catalogue:tree`, so
// an admin catalogue edit drops this page through `app/api/revalidate` within the second.
// The literal is required: Next statically analyses this export at build time and rejects
// an imported identifier ("Unknown identifier ... at revalidate"). It must stay equal to
// `CATALOGUE_REVALIDATE_SECONDS` in `lib/seo/tags.ts`, and `lib/seo/revalidate-config.test.ts`
// reads these files and fails if it does not.
export const revalidate = 3600;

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
