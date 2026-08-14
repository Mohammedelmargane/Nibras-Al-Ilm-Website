import { NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import type { ReactNode } from "react";

import { arabicFont, latinFont } from "../fonts";
import { Providers } from "../providers";
import { CurrencyEnvCheck } from "../../components/CurrencyEnvCheck";
import { SiteHeader } from "../../components/SiteHeader";
import { isValidLocale, localeDirection, routing } from "../../i18n/routing";
import "../globals.css";

const isDev = process.env.NODE_ENV !== "production";

type LocaleParams = { locale: string };

// Statically render both locales at build time (SSR-friendly, §14).
export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

// Minimal per-page metadata sourced from message files (SPEC §12 — no literals; Q8 defers
// sitemap/robots/JSON-LD to Phase 7).
export async function generateMetadata({
  params,
}: {
  params: Promise<LocaleParams>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "Metadata" });
  return {
    title: t("title"),
    description: t("description"),
  };
}

export default async function LocaleLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<LocaleParams>;
}) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }

  // Enable static rendering for this request's locale.
  setRequestLocale(locale);
  const messages = await getMessages();

  return (
    <html
      lang={locale}
      dir={localeDirection(locale)}
      className={`${arabicFont.variable} ${latinFont.variable}`}
    >
      <body className="font-sans">
        <NextIntlClientProvider messages={messages}>
          <Providers>
            {isDev && <CurrencyEnvCheck />}
            <SiteHeader />
            {children}
          </Providers>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
