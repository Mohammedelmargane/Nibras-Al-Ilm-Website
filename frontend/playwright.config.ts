import { defineConfig, devices } from "@playwright/test";

// The SPEC §14 browser harness: "Playwright for the checkout and configurator happy paths".
// Phase-6 T11 / Q17 — this is deliberately **not** part of `make test`. It needs a running API on a
// throwaway database, a Redis, and a production build of this app; `make test` stays the fast,
// hermetic gate that a hook can run on every edit. `make test-e2e` is the one supported way in: it
// rebuilds, resets `nibras_scratch`, starts the API against it and tears the whole thing down again
// (see the Makefile for why each of those is not optional).

// The built frontend under test. `make test-e2e` serves it here via the `webServer` below.
export const BASE_URL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

// The API the browser talks to. It has to agree with the `NEXT_PUBLIC_API_BASE_URL` the build was
// made with — the browser reads the baked-in value, not this one — so this exists for the
// globalSetup probe and for response-matching in the specs, not to point the app anywhere.
export const API_BASE_URL = process.env.E2E_API_BASE_URL ?? "http://localhost:8000";

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/fixtures/global-setup.ts",

  // One worker, no parallelism: every spec writes to the same scratch database through the same
  // API, and a guest cart is session state on a shared server. Concurrency here would not be a
  // speed-up, it would be a source of flakes that look like product defects.
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,

  // Generous: a cold `next start` compiles the route on first hit, and the configurator's first
  // paint waits on the inventory query, the lazy Fabric chunk and the §5.6 stole assets.
  timeout: 90_000,
  expect: { timeout: 10_000 },

  reporter: [["list"], ["html", { open: "never" }]],

  use: {
    baseURL: BASE_URL,
    // Kept for a failure and dropped for a pass, so a green run leaves nothing behind.
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },

  projects: [
    {
      name: "desktop",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } },
      grepInvert: /@mobile/,
    },
    {
      // §14: "Mobile-first. A large share of customers will design on a phone" — and the toolbar is
      // a different component at this width (a fixed bottom sheet, not a side column). A spec that
      // only ever ran at 1280 px would never touch it. 393 × 727 is the viewport the Phase-5
      // acceptance was run at and the one T12/T14 name in their verify clauses.
      name: "mobile",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 393, height: 727 },
        deviceScaleFactor: 2,
        isMobile: false,
        hasTouch: true,
      },
      grep: /@mobile/,
    },
  ],

  // `npm run start` serves the build `make test-e2e` just made. Reuse is **off** by default: the
  // whole point of rebuilding is that `NEXT_PUBLIC_API_BASE_URL` and every component are inlined at
  // build time, so silently attaching to a `next start` somebody left running in another shell
  // would test yesterday's code and report it as today's.
  webServer: {
    command: "npm run start",
    url: BASE_URL,
    reuseExistingServer: !!process.env.E2E_REUSE_SERVER,
    timeout: 120_000,
    stdout: "ignore",
    stderr: "pipe",
  },
});
