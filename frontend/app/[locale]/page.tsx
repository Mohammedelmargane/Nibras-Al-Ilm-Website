// Placeholder for T8 verification — replaced by the real storefront in T9.
// Renders only what proves the i18n/RTL/font foundation works: the localized site name,
// the active locale and resolved text direction, and one Arabic + one Latin sample line
// (confirming both next/font families load). No navigation, layout, data, or styling
// beyond what demonstrates direction is applied.
import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { isValidLocale, localeDirection } from "../../i18n/routing";

export default async function HomePage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);

  const tCommon = await getTranslations({ locale, namespace: "Common" });
  const tHome = await getTranslations({ locale, namespace: "Home" });
  const dir = localeDirection(locale);

  return (
    <main className="p-8">
      <h1>{tCommon("siteName")}</h1>
      <p>
        {tHome("activeLocale")}: {locale}
      </p>
      <p>
        {tHome("textDirection")}: {dir}
      </p>
      <p className="font-arabic">{tHome("arabicSample")}</p>
      <p className="font-latin">{tHome("latinSample")}</p>
    </main>
  );
}
