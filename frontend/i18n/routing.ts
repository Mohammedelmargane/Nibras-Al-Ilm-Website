import { defineRouting } from "next-intl/routing";

// Single source of truth for locales (SPEC §12): Arabic is the default; English is
// secondary. `localePrefix: "always"` keeps every route under /ar or /en; with
// `localeDetection` on (the default), `/` redirects by `Accept-Language`.
export const routing = defineRouting({
  locales: ["ar", "en"],
  defaultLocale: "ar",
  localePrefix: "always",

  // **No `NEXT_LOCALE` cookie, and this is what makes §14's "statically cacheable" possible at
  // all** (phase-7 T22). next-intl's middleware writes that cookie by default, and a response
  // carrying a `Set-Cookie` is one Next refuses to cache — so *every* storefront page answered
  // `Cache-Control: private, no-cache, no-store` regardless of its own `revalidate`, and no amount
  // of route configuration could change it. Found by curling a real `next start`; the build output
  // reports the routes as cacheable either way, which is why this hid.
  //
  // Nothing is lost that §12 asks for. §12 specifies that `/` redirects by `Accept-Language`, and
  // that still happens — `localeDetection` is untouched. What goes is the cookie *memory* of a
  // previous choice, which only ever applied to a bare `/` visit: with `localePrefix: "always"`
  // every real address already carries its locale, so a customer who switches to `/en` stays in
  // English through every link from there.
  localeCookie: false,
});

export type Locale = (typeof routing.locales)[number];

// Type guard narrowing an arbitrary string to a supported locale. (next-intl 3.x has no
// `hasLocale` export — that arrived in v4 — so validate against the routing list here.)
export function isValidLocale(value: string): value is Locale {
  return (routing.locales as readonly string[]).includes(value);
}

// RTL for Arabic, LTR otherwise (SPEC §12: `<html dir>` set per locale). Arabic is the
// only RTL locale we ship; extend this map, not scattered conditionals, if that changes.
export function localeDirection(locale: Locale): "rtl" | "ltr" {
  return locale === "ar" ? "rtl" : "ltr";
}

// The shop is in Libya (SPEC §2), so both languages resolve against the Libyan region: it is what
// makes number separators, currency conventions and date order come out the way a customer here
// expects. Lives beside the locale list because more than one tier needs it in more than one
// shape — `ar-LY` for `Intl` (`lib/format/numerals`), `ar_LY` for Open Graph (`lib/seo/urls`) —
// and two modules each writing "LY" is one edit away from disagreeing.
const LOCALE_REGION = "LY";

/** BCP-47 tag for `Intl` and `lang`-style consumers: `ar-LY`. */
export function bcp47Locale(locale: Locale): string {
  return `${locale}-${LOCALE_REGION}`;
}

/** Open Graph's `language_TERRITORY` form of the same tag: `ar_LY`. */
export function openGraphLocale(locale: Locale): string {
  return `${locale}_${LOCALE_REGION}`;
}
