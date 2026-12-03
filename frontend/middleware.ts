import createMiddleware from "next-intl/middleware";

import { routing } from "./i18n/routing";

// Locale routing at the edge: rewrites/redirects `/` → `/ar` or `/en` by `Accept-Language`
// (SPEC §12) and enforces the locale prefix on every page route.
export default createMiddleware(routing);

export const config = {
  // Match all paths except API routes, Next internals, and files with an extension.
  matcher: ["/((?!api|_next|_vercel|.*\\..*).*)"],
};
