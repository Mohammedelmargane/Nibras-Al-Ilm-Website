import { expect, test, type Page } from "@playwright/test";

import { signInAsAdmin } from "./fixtures/admin";
import { getApiJson, waitForApiJson } from "./fixtures/api";
import { t } from "./fixtures/messages";

// **§11's low-stock surface, walked the way the shop meets it** (phase-7 T15).
//
// > Inventory: stole stock, vinyl roll remaining length with low-stock alerts
//
// The movement half has been automatic since Phase 4 — `services/inventory` decrements on
// `in_production` and restocks on cancellation — so the numbers have always been right, and until
// this task nothing ever said them out loud. A roll ran down inside a column nobody opened, and the
// shop found out on press day.
//
// The T15 verify clause has three claims, two of which are about the *screen* and are what this
// spec exists for (the crossing and the deduped message are properties of the numbers, asserted
// directly in `backend/tests/test_inventory_alerts.py`):
//
//  1. the screen shows the remaining length **in metres**, derived from `stock_length_mm`;
//  2. a material at or below its threshold is shown as low, and the dashboard banner names it;
//  3. **restocking clears it** — with nothing to dismiss and no second thing to update, because
//     the banner is derived from current stock on every load rather than stored (D25).
//
// The roll is driven down and back up through `/admin/configurator/vinyl`, the form that owns the
// column: the inventory route is read-only on purpose, because two write paths onto one number is
// how the two of them drift. That is also what makes this a real round trip — the value goes in as
// metres, is stored as integer millimetres, and comes back out as metres on a different screen.
//
// Run in `ar`, the default locale, with `dir="rtl"` asserted (Rule 5).
//
// **What this spec may not do.** Rule 4 — it names no threshold and no seeded material: both
// thresholds are read from the payload and every figure it types is derived from them, so a shop
// that bands "low" somewhere else still passes. Rule 2 — it types a price per press and never
// asserts one. Rule 5 — every selector is a message key through `t()`.
//
// **It also never asserts that the banner is absent**, only that it does not name *this* colour:
// what else the seeded catalogue has left on its rolls is not this spec's business, and a spec that
// demanded an empty dashboard would be asserting on fixture data (Rule 4).

const LOCALE = "ar";

// The colour this spec creates, restocks and retires. Invented, not seeded — the spec creates the
// row it later looks for, which is what lets it name one at all (Rule 4).
const NEW_COLOUR = {
  nameAr: "أزرق التنبيه",
  nameEn: "Alert Blue",
  hex: "#2B4C8C",
  // Typed, never asserted (Rule 2).
  pricePerPressLyd: "5",
} as const;

/** The §11 read view, as much of it as this spec reads back. */
type AdminInventory = {
  stole_low_stock_qty: number;
  vinyl_low_stock_mm: number;
  stoles: { name_ar: string; stock_qty: number; is_low: boolean }[];
  vinyl: { name_en: string; stock_length_mm: number; is_low: boolean }[];
};

/**
 * Integer millimetres as the metres the form takes and the screen shows.
 *
 * Written out here rather than imported from `lib/format/length`: a spec that reused the app's own
 * converter could not tell the difference between "the screen divides by 1000" and "the screen and
 * the spec are wrong together". Both locales render Western digits (`numeralSystemForLocale`), so
 * the plain string is what appears on the page.
 */
function metres(millimetres: number): string {
  return String(millimetres / 1000);
}

/** Fill the roll-length field of whichever vinyl form is open, and save it. */
async function saveRollLength(page: Page, millimetres: number, submit: "create" | "save") {
  await page.getByLabel(t(LOCALE, "AdminConfigurator.stockLength")).fill(metres(millimetres));
  await page.getByRole("button", { name: t(LOCALE, `AdminConfigurator.${submit}`) }).click();
}

/**
 * Load the dashboard and wait for the banner's own data to land.
 *
 * The banner renders **nothing** while its query is in flight, so an absence assertion made
 * straight after `goto` would pass before the answer existed — green for a banner that was about to
 * name the colour. Waiting on the response the banner reads is what turns "the dashboard does not
 * say this" into a claim about a dashboard that has finished asking.
 */
async function openDashboard(page: Page) {
  const inventory = waitForApiJson(page, "GET", "/admin/inventory");
  await page.goto(`/${LOCALE}/admin`);
  await expect(page.getByRole("heading", { name: t(LOCALE, "Admin.productsTitle") })).toBeVisible();
  await inventory;
}

/** Open the vinyl screen and put the created colour's row into edit. */
async function editTheColour(page: Page) {
  await page.goto(`/${LOCALE}/admin/configurator/vinyl`);
  const row = page.getByRole("row", { name: new RegExp(NEW_COLOUR.nameAr) });
  await row.getByRole("button", { name: t(LOCALE, "AdminConfigurator.edit") }).click();
  await expect(
    page.getByRole("heading", { name: t(LOCALE, "AdminConfigurator.editTitle") }),
  ).toBeVisible();
}

test("a roll that runs low is shown as low, named on the dashboard, and cleared by restocking", async ({
  page,
}) => {
  await signInAsAdmin(page, LOCALE);

  // Both thresholds come off the payload, so the figures below are relative to whatever this shop
  // calls low (Rule 4). A shop that alerts only when a roll is empty has no "low" band to
  // demonstrate — that is a legitimate configuration (`inventory.vinyl_low_stock_mm` = 0 means
  // "tell me when it runs out"), and it is skipped rather than failed.
  const before = await getApiJson<AdminInventory>(page, "/admin/inventory");
  test.skip(
    before.vinyl_low_stock_mm <= 0,
    "this shop alerts only on an empty roll, so there is no low band to walk",
  );
  const low = before.vinyl_low_stock_mm; // exactly at the threshold is at-or-below it
  const stocked = before.vinyl_low_stock_mm + 5_000; // five metres clear of it

  await test.step("the shop adds a colour with a full roll", async () => {
    await page.goto(`/${LOCALE}/admin/configurator/vinyl`);
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.newVinyl") }).click();
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameAr")).fill(NEW_COLOUR.nameAr);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameEn")).fill(NEW_COLOUR.nameEn);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.hex")).fill(NEW_COLOUR.hex);
    await page
      .getByLabel(t(LOCALE, "AdminConfigurator.pricePerPress"))
      .fill(NEW_COLOUR.pricePerPressLyd);

    // The finish vocabulary is the platform's; the spec takes whichever option is offered (Rule 4).
    const finish = page.getByLabel(t(LOCALE, "AdminConfigurator.finish"));
    const firstFinish = await finish.locator("option").first().getAttribute("value");
    if (!firstFinish) throw new Error("e2e: the finish select offered no options");
    await finish.selectOption(firstFinish);

    await saveRollLength(page, stocked, "create");
    await expect(page.getByRole("cell", { name: NEW_COLOUR.nameAr })).toBeVisible();
  });

  await test.step("the stock screen reads it in metres, and calls it in stock", async () => {
    await page.goto(`/${LOCALE}/admin/inventory`);
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminInventory.title") }),
    ).toBeVisible();

    // Metres on the screen, millimetres on the row — the conversion the §3/§11 unit deviation
    // exists to keep in one place.
    const row = page.getByRole("row", { name: new RegExp(NEW_COLOUR.nameAr) });
    await expect(
      row.getByText(t(LOCALE, "AdminInventory.metres", { metres: metres(stocked) })),
    ).toBeVisible();
    await expect(row.getByText(t(LOCALE, "AdminInventory.ok"))).toBeVisible();

    const view = await getApiJson<AdminInventory>(page, "/admin/inventory");
    const saved = view.vinyl.find((colour) => colour.name_en === NEW_COLOUR.nameEn);
    expect(saved, "the new colour is not on the stock view").toBeDefined();
    expect(saved?.stock_length_mm).toBe(stocked);
    expect(saved?.is_low).toBe(false);
  });

  await test.step("§11's other half — a stole is counted, not measured", async () => {
    // Whatever the shop has on sale, not a named pair (Rule 4). An empty catalogue is a legitimate
    // state of the screen and has its own empty copy, so it is not a failure here.
    const view = await getApiJson<AdminInventory>(page, "/admin/inventory");
    const stole = view.stoles[0];
    test.skip(stole === undefined, "no stole is on sale, so there is no count to read");
    await page.goto(`/${LOCALE}/admin/inventory`);
    await expect(
      page
        .getByRole("row", { name: new RegExp(stole.name_ar) })
        .first()
        .getByText(t(LOCALE, "AdminInventory.units", { count: String(stole.stock_qty) })),
    ).toBeVisible();
  });

  await test.step("the dashboard says nothing about a roll that is not low", async () => {
    await openDashboard(page);
    await expect(page.getByText(NEW_COLOUR.nameAr)).toHaveCount(0);
  });

  await test.step("the roll runs down to the threshold and the screen says low", async () => {
    await editTheColour(page);
    await saveRollLength(page, low, "save");

    await page.goto(`/${LOCALE}/admin/inventory`);
    const row = page.getByRole("row", { name: new RegExp(NEW_COLOUR.nameAr) });
    await expect(
      row.getByText(t(LOCALE, "AdminInventory.metres", { metres: metres(low) })),
    ).toBeVisible();
    await expect(row.getByText(t(LOCALE, "AdminInventory.low"))).toBeVisible();

    // At the threshold, not below it: "at or below" is the band the alert fired against, and the
    // screen has to agree with the message the shop received (D26).
    const view = await getApiJson<AdminInventory>(page, "/admin/inventory");
    const saved = view.vinyl.find((colour) => colour.name_en === NEW_COLOUR.nameEn);
    expect(saved?.stock_length_mm).toBe(low);
    expect(saved?.is_low).toBe(true);
  });

  await test.step("the dashboard banner names it, on the surface staff open daily", async () => {
    await openDashboard(page);
    const banner = page.getByRole("status");
    await expect(banner).toBeVisible();
    await expect(banner.getByText(t(LOCALE, "AdminInventory.bannerTitle"))).toBeVisible();
    await expect(banner.getByText(NEW_COLOUR.nameAr)).toBeVisible();
  });

  await test.step("restocking clears it — no dismissal, nothing else to update", async () => {
    await editTheColour(page);
    await saveRollLength(page, stocked, "save");

    await openDashboard(page);
    await expect(page.getByText(NEW_COLOUR.nameAr)).toHaveCount(0);

    await page.goto(`/${LOCALE}/admin/inventory`);
    await expect(
      page
        .getByRole("row", { name: new RegExp(NEW_COLOUR.nameAr) })
        .getByText(t(LOCALE, "AdminInventory.ok")),
    ).toBeVisible();
  });

  await test.step("a retired colour leaves the stock screen, keeping its row", async () => {
    // Retired rows do not alert and are not shown: a colour the shop has withdrawn cannot be
    // pressed, so "it is low" is not a fact anyone can act on (D25). The row itself survives —
    // a placed design resolves its vinyl by id.
    await page.goto(`/${LOCALE}/admin/configurator/vinyl`);
    const row = page.getByRole("row", { name: new RegExp(NEW_COLOUR.nameAr) });
    await row.getByRole("button", { name: t(LOCALE, "AdminConfigurator.retire") }).click();
    await expect(row.getByText(t(LOCALE, "AdminConfigurator.inactive"))).toBeVisible();

    await page.goto(`/${LOCALE}/admin/inventory`);
    await expect(page.getByRole("row", { name: new RegExp(NEW_COLOUR.nameAr) })).toHaveCount(0);
  });
});
