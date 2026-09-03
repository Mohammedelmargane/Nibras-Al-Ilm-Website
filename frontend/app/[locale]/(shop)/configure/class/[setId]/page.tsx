import { setRequestLocale, getTranslations } from "next-intl/server";
import { notFound } from "next/navigation";

import { ClassTable } from "../../../../../../components/personalization/ClassTable";
import { isValidLocale } from "../../../../../../i18n/routing";

type PageParams = { locale: string; setId: string };

// The §7 class table (phase-6 Q16 — its own route, reached from the configurator once the master
// carries a marked field). Client-driven and **not** server-prefetched: a personalisation set is
// session-scoped like a design or a cart, so the fetch has to carry the browser's own cookie.
//
// The set id in the URL is not a credential. The API resolves the owner from the session and
// answers the same generic 404 for a set this session does not own as for one that never existed
// (anti-enumeration, matching designs and assets), so a guessed id shows the not-found message and
// nothing else. This page validates the locale and frames the table.
export default async function ClassTablePage({ params }: { params: Promise<PageParams> }) {
  const { locale, setId } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  const t = await getTranslations("Personalization");

  return (
    <main className="mx-auto max-w-5xl space-y-4 p-4">
      <div>
        <h1 className="text-lg font-semibold">{t("title")}</h1>
        <p className="text-sm text-neutral-600">{t("intro")}</p>
      </div>
      <ClassTable setId={setId} />
    </main>
  );
}
