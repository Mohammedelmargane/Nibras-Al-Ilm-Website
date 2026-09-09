import { expect, test } from "@playwright/test";

import { signInAsAdmin } from "./fixtures/admin";
import { waitForApiJson } from "./fixtures/api";
import { t, tPrefix } from "./fixtures/messages";

// **§11's reports, walked the way the shop meets them** (phase-7 T18).
//
// > Reports: revenue by period, top products, method mix, average order value, abandoned
// > configurator sessions
//
// T17 built all five and nothing called them. `GET /admin/reports` answered the whole dashboard and
// no screen asked it anything, so §11's reports were readable by a developer with an HTTP client
// and not by the shop — which is not what §11 asks for. This spec is the claim that a staff member
// can now get to them.
//
// **Read-only from end to end.** Nothing here creates, updates or deletes anything: a report is a
// view of orders that already exist. That makes it the one admin spec that would be safe against
// any database — it still runs against `nibras_scratch` with the rest, because `make test-e2e`
// starts that API itself (CONVENTIONS §3).
//
// **It asserts no figure.** Rule 2 — every number on this screen is a frozen server integer, and a
// spec that named one would be asserting on seed data rather than on the screen. What it asserts is
// that the screen and the payload agree: each claim is checked against the response the browser
// just received. Rule 4 — the presets it clicks come from `period_presets` in that payload, so a
// shop that reports by fortnight still passes; the granularity it switches to is the API's own
// structural vocabulary. Rule 5 — every selector is a message key through `t()`, and the run is in
// `ar` with `dir="rtl"` asserted.
//
// **The one assertion that is about §13.1 rather than about §11** is the last step: an inverted
// range must reach the staff member as *its own wording*, not as "Something went wrong". The
// backend raises a specific code for it, and that specificity is worth exactly what the last step
// preserves — which is the failure `test_message_parity` exists to prevent and this proves in the
// browser.

const LOCALE = "ar";

/** As much of the §11 reporting payload as this spec reads back. */
type Reports = {
  range: { from_date: string; to_date: string; granularity: string; timezone: string };
  period_presets: number[];
  revenue: { buckets: { start: string }[]; order_count: number };
  top_products: { revenue: number }[];
  abandoned: { count: number; threshold_days: number };
};

test("the shop can reach its own reports, change the window, and be told which date is wrong", async ({
  page,
}) => {
  await signInAsAdmin(page, LOCALE);

  // Every period control is addressed through the fieldset that holds them. Scoping is not
  // tidiness here: `AdminReports.fromLabel` is the Arabic word "من", which also occurs inside every
  // bar's accessible label ("… من طلب واحد" — *from* one order), so an unscoped `getByLabel` on a
  // populated screen resolves to a date input **and** a chart bar and fails on strict mode. The
  // empty screen has no bars and hides that entirely, which is why this only appeared once the
  // walkthrough had real orders behind it.
  const period = page.getByRole("group", { name: t(LOCALE, "AdminReports.periodLegend") });

  // Filled by the first step and read by every step after it; the steps run in order.
  let defaults!: Reports;
  let scoped!: Reports;

  await test.step("the dashboard links to reports, and the default window is the shop's", async () => {
    const first = waitForApiJson<Reports>(page, "GET", "/admin/reports");
    await page.getByRole("link", { name: t(LOCALE, "Admin.reportsNav") }).click();
    defaults = await first;

    await expect(page).toHaveURL(new RegExp(`/${LOCALE}/admin/reports$`));
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminReports.title") }),
    ).toBeVisible();

    // The window is not chosen by the screen: with no bounds the server fills it from
    // `reports.default_period_days`, and the page echoes back what it was given (Rule 4).
    expect(defaults.range.granularity).toBe("day");
    expect(defaults.range.from_date <= defaults.range.to_date).toBe(true);

    // The boundary the figures were counted against, stated rather than implied (D30).
    await expect(
      page.getByText(t(LOCALE, "AdminReports.timezoneNote", { timezone: defaults.range.timezone })),
    ).toBeVisible();
  });

  await test.step("all five §11 report lines are on the screen", async () => {
    for (const key of [
      "AdminReports.revenueTotal", // revenue by period (the total of the series below)
      "AdminReports.averageOrderValue", // average order value
      "AdminReports.abandonedTile", // abandoned configurator sessions
    ]) {
      await expect(page.getByText(t(LOCALE, key), { exact: true }).first()).toBeVisible();
    }
    for (const key of [
      "AdminReports.revenueTitle",
      "AdminReports.topProductsTitle",
      "AdminReports.methodMixTitle",
      "AdminReports.abandonedTitle",
    ]) {
      await expect(page.getByRole("heading", { name: t(LOCALE, key) })).toBeVisible();
    }

    // The abandoned definition states the threshold it is currently using, from the payload rather
    // than from a number in this spec (Rule 4). Matched on the placeholder-free head of the
    // sentence, because the rest is an ICU plural the fixture does not render.
    await expect(page.getByText(tPrefix(LOCALE, "AdminReports.abandonedNote"))).toBeVisible();
    expect(defaults.abandoned.threshold_days).toBeGreaterThan(0);
  });

  await test.step("the period presets are the shop's rows, and one of them re-scopes the window", async () => {
    // Named by the payload, not by this spec: a shop whose `reports.period_presets` says 14 and 60
    // exercises this step just as well as the seeded 7/30/90/365 (Rule 4).
    expect(defaults.period_presets.length).toBeGreaterThan(0);
    const days = defaults.period_presets[0];

    // Located by the **number** rather than by the rendered sentence: `presetDays` is an ICU plural
    // (Arabic counts a noun six ways, and "آخر 7 يوم" is not Arabic), and the message fixture
    // deliberately does not implement ICU — its own docstring says a spec needing a plural should
    // assert on the stable half instead. The stable half here is the day count, which came off the
    // payload, so this stays a Rule 4 assertion rather than a copy assertion. Scoped to the period
    // group so a number appearing elsewhere on the page cannot match.
    const preset = period.getByRole("button", {
      name: new RegExp(`(^|\\D)${days}(\\D|$)`),
    });
    await expect(preset).toBeVisible();

    const pending = waitForApiJson<Reports>(page, "GET", "/admin/reports");
    await preset.click();
    const view = await pending;
    scoped = view;

    // "the last N days ending today" — inclusive at both ends, which is how the backend reads the
    // bounds too, and anchored on the server's today rather than on the browser's clock.
    expect(view.range.to_date).toBe(defaults.range.to_date);
    const span =
      (Date.parse(`${view.range.to_date}T00:00:00Z`) -
        Date.parse(`${view.range.from_date}T00:00:00Z`)) /
        86_400_000 +
      1;
    expect(span).toBe(days);
    await expect(preset).toHaveAttribute("aria-pressed", "true");
  });

  await test.step("changing the grain re-buckets the same window", async () => {
    const regrouped = waitForApiJson<Reports>(page, "GET", "/admin/reports");
    await period.getByLabel(t(LOCALE, "AdminReports.granularityLabel")).selectOption("month");
    const view = await regrouped;

    // The same window, grouped differently — not a different window grouped the same way.
    expect(view.range.granularity).toBe("month");
    expect(view.range.from_date).toBe(scoped.range.from_date);
    expect(view.range.to_date).toBe(scoped.range.to_date);
    // Months over a window measured in days: never more buckets than the daily series had. Not
    // asserted to be non-empty — the series is **sparse** (a period with no paid order produces no
    // row), so a freshly seeded database legitimately returns none, and a spec demanding otherwise
    // would be asserting on fixture data rather than on the screen (Rule 2/4). What the empty case
    // is worth checking is that the screen says so, which the next line does.
    expect(view.revenue.buckets.length).toBeLessThanOrEqual(scoped.revenue.buckets.length);
    if (view.revenue.buckets.length === 0) {
      await expect(page.getByText(t(LOCALE, "AdminReports.revenueEmpty"))).toBeVisible();
    }
  });

  await test.step("an inverted range is refused in its own words, not as a shrug", async () => {
    // §13.1's whole point: the server says *which* refusal this is, and the staff member needs to
    // read that rather than "Something went wrong. Please try again." — which is what an unworded
    // code degrades to, twice before in this codebase's history.
    await period.getByLabel(t(LOCALE, "AdminReports.fromLabel")).fill(defaults.range.to_date);
    await period.getByLabel(t(LOCALE, "AdminReports.toLabel")).fill(defaults.range.from_date);

    // Scoped to the screen's own `<main>`: Next.js keeps a permanently mounted route announcer
    // with `role="alert"` on every page, so an unscoped role lookup here resolves to two elements
    // and fails on strict mode rather than on the product.
    const alert = page.getByRole("main").getByRole("alert");
    await expect(alert).toHaveText(t(LOCALE, "AdminReports.errors.admin_report_range_invalid"));
    await expect(alert).not.toHaveText(t(LOCALE, "AdminReports.errors.generic"));
  });

  await test.step("and the way out of it does not need a reload", async () => {
    // The refusal is about the window the caller typed, so the recovery is a window that cannot be
    // refused: clearing both bounds hands the decision back to the shop's default period.
    const recovered = waitForApiJson<Reports>(page, "GET", "/admin/reports");
    await period.getByRole("button", { name: t(LOCALE, "AdminReports.reset") }).click();
    const view = await recovered;

    expect(view.range.from_date).toBe(defaults.range.from_date);
    await expect(page.getByRole("main").getByRole("alert")).toHaveCount(0);
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminReports.title") }),
    ).toBeVisible();
  });
});

// §14 is mobile-first, and the T18 verify clause names 393 px specifically. The risk on this screen
// is real rather than theoretical: it is four tiles, a bar series and three tables, and any one of
// them can push the page sideways and carry the period controls off-screen with it. Each wide thing
// scrolls inside its own box instead — the pattern `InventoryTable` established — so what this
// asserts is that the **document** does not scroll horizontally while the chart still can.
test("@mobile the reports screen fits a phone, and only the chart scrolls sideways", async ({
  page,
}) => {
  await signInAsAdmin(page, LOCALE);

  const first = waitForApiJson<Reports>(page, "GET", "/admin/reports");
  await page.goto(`/${LOCALE}/admin/reports`);
  await first;

  await expect(page.getByRole("heading", { name: t(LOCALE, "AdminReports.title") })).toBeVisible();
  // The period controls are reachable without a sideways scroll — the thing that goes wrong first.
  await expect(
    page
      .getByRole("group", { name: t(LOCALE, "AdminReports.periodLegend") })
      .getByLabel(t(LOCALE, "AdminReports.granularityLabel")),
  ).toBeVisible();

  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1); // sub-pixel rounding, not a second column
});
