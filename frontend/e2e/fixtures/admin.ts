import { expect, type Page } from "@playwright/test";

import { t, type Locale } from "./messages";

// A staff session in the browser (phase-7 T8) — the first one the harness has had. Every spec
// before this walked a customer; §15's Phase-7 acceptance has a second half that only staff can
// see, so signing in became a fixture rather than a step.
//
// **The credentials are the seed's own, read from the seed's own environment variables.**
// `backend/scripts/seed.py` takes `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` with these defaults,
// and `make test-e2e` reseeds `nibras_scratch` from the same shell — so naming the variables here
// rather than the values means a machine that overrides them has one place to do it, and this file
// holds no password that is true anywhere but a throwaway database.

export const ADMIN = {
  email: process.env.SEED_ADMIN_EMAIL ?? "admin@nibras.ly",
  password: process.env.SEED_ADMIN_PASSWORD ?? "changeme-admin",
} as const;

/**
 * Sign in through the §11 admin login form and land on the dashboard.
 *
 * Through the form rather than by posting to `/auth/login` directly: the session cookie and the
 * §13.7 CSRF token are set by that response and read back by `useAuth`, and a spec that installed a
 * cookie itself would be asserting against a session no real admin ever has.
 */
export async function signInAsAdmin(page: Page, locale: Locale): Promise<void> {
  await page.goto(`/${locale}/admin/login`);
  await page.getByLabel(t(locale, "Admin.email")).fill(ADMIN.email);
  await page.getByLabel(t(locale, "Admin.password")).fill(ADMIN.password);
  await page.getByRole("button", { name: t(locale, "Admin.signIn") }).click();
  // `RequireAdmin` renders nothing until the ["me"] query resolves, so the dashboard heading is the
  // signal that the session is live — not the URL, which changes first.
  await expect(page).toHaveURL(new RegExp(`/${locale}/admin$`));
  await expect(page.getByRole("heading", { name: t(locale, "Admin.productsTitle") })).toBeVisible();
}
