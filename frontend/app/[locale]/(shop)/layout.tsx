import type { ReactNode } from "react";

import { SiteHeader } from "../../../components/SiteHeader";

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
export default function ShopLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <SiteHeader />
      {children}
    </>
  );
}
