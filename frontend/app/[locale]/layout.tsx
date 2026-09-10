import { NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import type { ReactNode } from "react";

import { arabicFont, latinFont } from "../fonts";
import { Providers } from "../providers";
import { CurrencyEnvCheck } from "../../components/CurrencyEnvCheck";
import { ErrorTracking } from "../../components/ErrorTracking";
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

// The locale shell: `<html lang dir>`, the two font families, the intl provider and the query
// client — everything every page under `/[locale]` needs, and nothing a particular page might not.
//
// **The site header is deliberately not here.** It lives in `(shop)/layout.tsx`, so a page outside
// that route group renders bare; see that file for why §7's class link is one.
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
            {/* Renders nothing, and with no NEXT_PUBLIC_SENTRY_DSN set it fetches nothing either
                (§14, phase-7 T19). Unlike CurrencyEnvCheck it is mounted in production too —
                production is the environment whose errors nobody is watching. */}
            <ErrorTracking />
            {children}
          </Providers>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
