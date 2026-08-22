import { setRequestLocale, getTranslations } from "next-intl/server";
import { notFound } from "next/navigation";

import { ConfiguratorView } from "../../../components/configurator/ConfiguratorView";
import { isValidLocale } from "../../../i18n/routing";

type PageParams = { locale: string };

// The stole configurator (SPEC §5). Client-driven (Fabric canvas + TanStack inventory + Zustand
// session state), so nothing is server-prefetched — the view fetches client-side. No route param:
// the StolePicker drives selection (T10 may add per-stole deep links). This page validates the
// locale and frames the view; T10 extends it with the text tool + save/add-to-cart.
export default async function ConfigurePage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  const t = await getTranslations("Configurator");

  return (
    <main className="p-4">
      <h1 className="mx-auto max-w-5xl px-4 text-lg font-semibold">{t("title")}</h1>
      <ConfiguratorView />
    </main>
  );
}
