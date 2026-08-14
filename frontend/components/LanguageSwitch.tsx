"use client";

import { useLocale, useTranslations } from "next-intl";

import { Link, usePathname } from "../i18n/navigation";
import { routing } from "../i18n/routing";

// Switches locale while preserving the current route. `usePathname` (next-intl navigation)
// returns the path without the locale prefix; each Link re-adds the target locale, so
// /ar/product/x ↔ /en/product/x lands on the same product (SPEC §15 acceptance).
export function LanguageSwitch() {
  const active = useLocale();
  const pathname = usePathname();
  const t = useTranslations("Common");

  return (
    <nav aria-label={t("languageSwitch")} className="flex items-center gap-3">
      {routing.locales.map((locale) => (
        <Link
          key={locale}
          href={pathname}
          locale={locale}
          aria-current={locale === active ? "true" : undefined}
          className={locale === active ? "font-bold underline" : "underline"}
        >
          {locale === "ar" ? t("switchToArabic") : t("switchToEnglish")}
        </Link>
      ))}
    </nav>
  );
}
