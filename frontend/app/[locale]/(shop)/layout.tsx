import { setRequestLocale } from "next-intl/server";
import type { ReactNode } from "react";

import { SiteHeader } from "../../../components/SiteHeader";
import { isValidLocale } from "../../../i18n/routing";

// The storefront's chrome, and the whole reason this route group exists.
//
// `SiteHeader` used to sit in `app/[locale]/layout.tsx`, which put the shop's navigation on every
// page under the locale — including §7's class link, a page a graduate opens from a forwarded
// message to type their own name into. That page is not a shop entry point: it has no session, no
// account and nothing to browse, and the header offers a cart it will never fill.
//
// A nested layout cannot *remove* a parent's chrome, so the split is done the way the App Router
// does it — a route group. Everything the customer and the admin navigate lives in `(shop)` and
// gets the header from here; a page outside the group renders under the bare locale layout. Route
// groups do not appear in URLs, so every address is exactly what it was.
//
// **`setRequestLocale` is called here, and it is load-bearing rather than ceremonial** (§14,
// phase-7 T22). `SiteHeader` is a *server* component that calls `getTranslations()`, and with no
// locale in next-intl's request store that call falls back to reading `headers()` — which opts the
// **entire storefront subtree** out of static rendering. Every catalogue page under this layout
// then answers `Cache-Control: no-store` no matter what its own `revalidate` says, and §14's
// "statically cacheable" clause becomes a comment. Found by curling the headers off a real
// `next start`: nothing else shows it, because the build output still lists the routes as
// cacheable.
export default async function ShopLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (isValidLocale(locale)) {
    setRequestLocale(locale);
  }

  return (
    <>
      <SiteHeader />
      {children}
    </>
  );
}
