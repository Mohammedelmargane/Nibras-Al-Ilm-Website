import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { GuidedOrderView } from "../../../../components/guided/GuidedOrderView";
import { isValidLocale } from "../../../../i18n/routing";

type PageParams = { locale: string };

// Ordering a stole by answering steps (T43) — the alternative to `/configure` for a customer who
// wants a personal stole and not a design tool. Client-driven like the editor (the shop's stoles,
// fonts and vinyl palette are fetched, not prefetched), so this page validates the locale and frames
// the view. The shop finishes the artwork afterwards; the customer's answers become a real design
// (`services/guided`), which is what keeps pricing, the proof gate and production unchanged.
export default async function OrderStolePage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  const t = await getTranslations("GuidedOrder");

  return (
    <main className="p-6">
      <h1 className="mb-2 text-2xl font-bold">{t("title")}</h1>
      <p className="mb-6 max-w-prose text-sm text-gray-600">{t("intro")}</p>
      <GuidedOrderView />
    </main>
  );
}
