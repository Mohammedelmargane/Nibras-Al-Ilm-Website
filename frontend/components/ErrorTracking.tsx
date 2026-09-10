"use client";

import { useEffect } from "react";

import { isErrorTrackingEnabled, sentryDsn, sentryEnvironment } from "../lib/observability/config";
import { scrubUrl } from "../lib/observability/scrub";

// The browser half of SPEC §14's Sentry (phase-7 T19). Renders nothing; the layout mounts it beside
// `CurrencyEnvCheck`, which is the same shape for the same reason.
//
// **Three deliberate choices, each with a cost attached:**
//
// 1. `@sentry/browser`, not `@sentry/nextjs`. The Next SDK wraps `next.config`, wants an auth token
//    for source-map upload and makes the *build* depend on Sentry — the opposite of the optional,
//    DSN-gated thing Q20/D31 asks for. What is needed here is the browser SDK, which is what T19
//    names.
//
// 2. **A dynamic import behind the DSN check.** With no DSN — the shipped default and what the shop
//    runs — the SDK is never fetched, so it stays out of the initial chunk entirely and §14's bundle
//    budget (`bundle-budget.json`) is untouched. That budget has ~12 kB of shared headroom and the
//    SDK is several times that, so a static import would fail `make build` outright, and raising the
//    ceiling to carry an error tracker a customer never benefits from would be the wrong trade on
//    the one page §14 measures.
//
// 3. **Errors only.** Performance tracing is opt-in in the browser SDK and is deliberately not
//    opted into: it is a materially bigger bundle answering a question §14 does not ask, which is
//    also why there is no frontend traces-sample-rate knob to match the backend's. The default
//    integrations are kept as they come — `Breadcrumbs` in particular, because the trail of fetch
//    URLs and console lines is most of what makes a browser error diagnosable, and `beforeBreadcrumb`
//    below is what makes keeping it safe.
//
// Loading is fire-and-forget: an error tracker that could itself break the page it is watching would
// be worse than none, so a failed import is swallowed.
export function ErrorTracking() {
  useEffect(() => {
    if (!isErrorTrackingEnabled()) return;

    let cancelled = false;
    void import("@sentry/browser")
      .then((Sentry) => {
        if (cancelled) return;
        Sentry.init({
          dsn: sentryDsn,
          environment: sentryEnvironment,
          // No IP address, no cookies, no user identity (§13.7, D2) — the browser SDK's default,
          // stated rather than assumed because it is the whole PII posture on this tier.
          sendDefaultPii: false,
          beforeBreadcrumb(breadcrumb) {
            const url = breadcrumb.data?.url;
            if (typeof url === "string") {
              breadcrumb.data = { ...breadcrumb.data, url: scrubUrl(url) };
            }
            return breadcrumb;
          },
          beforeSend(event) {
            // §7's class link and §8's proof link put a capability secret in the path, and the page
            // the customer was on is the page that failed — so the event's own URL is the most
            // likely place for one to ride out. See `lib/observability/scrub.ts`.
            if (event.request?.url) {
              event.request.url = scrubUrl(event.request.url);
            }
            return event;
          },
        });
      })
      .catch(() => {
        // The tracker failing to load is not the page's problem to surface.
      });

    return () => {
      cancelled = true;
    };
  }, []);

  return null;
}
