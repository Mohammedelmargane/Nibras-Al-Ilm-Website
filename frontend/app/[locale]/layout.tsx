import { NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import type { ReactNode } from "react";

import { arabicFont, latinFont } from "../fonts";
import { Providers } from "../providers";
import { CurrencyEnvCheck } from "../../components/CurrencyEnvCheck";
import { ErrorTracking } from "../../components/ErrorTracking";
import { absoluteUrl, localeAlternates, localePath, siteUrl } from "../../lib/seo/urls";
import {
  isValidLocale,
  localeDirection,
  openGraphLocale,
  routing,
  type Locale,
} from "../../i18n/routing";
import "../globals.css";

const isDev = process.env.NODE_ENV !== "production";

type LocaleParams = { locale: string };

// Statically render both locales at build time (SSR-friendly, §14).
export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

// Site-wide metadata, sourced from message files (SPEC §12 — no literals). Every page under
// `/[locale]` inherits this and overrides what it has something better to say about; §14's full
// set — canonical, `hreflang`, Open Graph, Twitter — starts here so no page can forget it.
export async function generateMetadata({
  params,
}: {
  params: Promise<LocaleParams>;
}): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "Metadata" });
  const base = siteUrl();
  const activeLocale: Locale = isValidLocale(locale) ? locale : routing.defaultLocale;
  const url = absoluteUrl(localePath(activeLocale), base);

  return {
    // Resolves every relative URL any page's metadata produces. Without it Next emits relative
    // `og:url`/`og:image`, which no scraper follows.
    metadataBase: new URL(base),
    title: {
      default: t("title"),
      // A product page sets a bare product name and gets "Name — Nibras Al-Ilm" in the tab and in
      // search results, rather than repeating the shop name in every `generateMetadata`.
      template: `%s — ${t("siteName")}`,
    },
    description: t("description"),
    alternates: { canonical: url, languages: localeAlternates("", base) },
    openGraph: {
      type: "website",
      siteName: t("siteName"),
      title: t("title"),
      description: t("description"),
      url,
      locale: openGraphLocale(activeLocale),
      alternateLocale: routing.locales
        .filter((other) => other !== activeLocale)
        .map(openGraphLocale),
    },
    // `summary`, not `summary_large_image`: the shop has supplied no social card, and claiming a
    // large-image card with no image renders as a broken one. The product pages, which do have an
    // image, upgrade it themselves.
    twitter: { card: "summary", title: t("title"), description: t("description") },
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
