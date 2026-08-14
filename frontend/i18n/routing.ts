import { defineRouting } from "next-intl/routing";

// Single source of truth for locales (SPEC §12): Arabic is the default; English is
// secondary. `localePrefix: "always"` keeps every route under /ar or /en; with
// `localeDetection` on (the default), `/` redirects by `Accept-Language`.
export const routing = defineRouting({
  locales: ["ar", "en"],
  defaultLocale: "ar",
  localePrefix: "always",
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
