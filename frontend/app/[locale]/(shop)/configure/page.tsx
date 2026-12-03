import { setRequestLocale, getTranslations } from "next-intl/server";
import { notFound } from "next/navigation";

import { ConfiguratorView } from "../../../../components/configurator/ConfiguratorView";
import { isValidLocale } from "../../../../i18n/routing";

type PageParams = { locale: string };
type PageSearch = { design?: string };

// The stole configurator (SPEC §5). Client-driven (Fabric canvas + TanStack inventory + Zustand
// session state), so nothing is server-prefetched — the view fetches client-side. The StolePicker
// drives selection; `?design=<id>` resumes a saved design (§5.3). This page validates the locale
// and frames the view.
export default async function ConfigurePage({
  params,
  searchParams,
}: {
  params: Promise<PageParams>;
  searchParams: Promise<PageSearch>;
}) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  const { design } = await searchParams;
  const t = await getTranslations("Configurator");

  return (
    <main className="p-4">
      <h1 className="mx-auto max-w-5xl px-4 text-lg font-semibold">{t("title")}</h1>
      <ConfiguratorView resumeDesignId={design} />
    </main>
  );
}
