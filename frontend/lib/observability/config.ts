// Single point that reads the public error-tracking env, mirroring `lib/config.ts` for currency.
// Nothing else reads these vars. Documented in frontend/.env.example and mirrored from the
// backend's SENTRY_* keys (SPEC §14, phase-7 T19 / Q20 D31).
//
// NEXT_PUBLIC_* are inlined at build time, so referencing them by full name is required — a
// computed lookup like `process.env[name]` reads as undefined in the browser bundle.
//
// **Empty DSN is the shipped default and the state the shop runs in**: the browser SDK is then
// never downloaded, never initialised, and no event ever leaves the page. See
// `components/ErrorTracking.tsx` for why that also matters to the §14 bundle budget.

export const sentryDsn = process.env.NEXT_PUBLIC_SENTRY_DSN ?? "";

export const sentryEnvironment = process.env.NEXT_PUBLIC_SENTRY_ENVIRONMENT ?? "development";

export function isErrorTrackingEnabled(): boolean {
  return sentryDsn.trim().length > 0;
}
