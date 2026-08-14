import { getTranslations } from "next-intl/server";

import { Link } from "../../i18n/navigation";

// Localized 404 for anything under /[locale] — reached when a page calls notFound() (unknown
// or inactive product/category slug).
export default async function NotFound() {
  const t = await getTranslations("NotFound");

  return (
    <main className="p-6">
      <h1 className="mb-2 text-2xl font-bold">{t("title")}</h1>
      <p className="mb-6">{t("message")}</p>
      <Link href="/" className="underline">
        {t("backHome")}
      </Link>
    </main>
  );
}
