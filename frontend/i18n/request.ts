import { getRequestConfig } from "next-intl/server";

import { isValidLocale, routing } from "./routing";

// Resolves the active locale for a request and loads its message file. An unknown or
// missing locale falls back to the default (Arabic) rather than erroring (SPEC §12).
export default getRequestConfig(async ({ requestLocale }) => {
  const requested = await requestLocale;
  const locale = requested && isValidLocale(requested) ? requested : routing.defaultLocale;

  return {
    locale,
    messages: (await import(`../messages/${locale}.json`)).default,
  };
});
