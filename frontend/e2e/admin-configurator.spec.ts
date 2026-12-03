import { expect, test } from "@playwright/test";

import { signInAsAdmin } from "./fixtures/admin";
import { getApiJson } from "./fixtures/api";
import { t } from "./fixtures/messages";

// **§15's "no code deployment" claim, performed by the shop** (phase-7 T14a).
//
// > Adding a new stole colour to the database changes the UI with no code deployment.
//
// That sentence has been true of the *database* since Phase 3 and true of the *API* since T13. What
// it was never true of is the shop: until this screen there was no way to add a colour that did not
// involve an engineer with an HTTP client, which is what §11's "configurator inventory CRUD" line
// asks for and why the phase plan calls T14 launch-blocking. So the loop asserted here is the whole
// one — an admin fills in a form, and a customer's editor offers the swatch — with nothing in
// between but the running system.
//
// Vinyl is the surface this slice builds because it is the one §11 names for **restocking**, the
// routine weekly act, and the one T14's own acceptance clause is written about.
//
// Run in `ar`, the default locale, with `dir="rtl"` asserted on both halves: the dashboard is a
// day-one Arabic surface, not a later localisation pass (Rule 5).
//
// **What this spec may not do.** Rule 2 — it types a price and never asserts one; what a press pass
// costs is the server's arithmetic and pytest's business. Rule 4 — the finish is read off the
// select's own options rather than named here, because the vocabulary is the platform's and the
// *values* are the shop's. Rule 5 — every selector is a message key through `t()`.

const LOCALE = "ar";

// The colour this spec creates. A name and a hex it is safe to invent, because the spec creates the
// row it later looks for — unlike the seeded inventory, which no spec may name (Rule 4). Distinctive
// enough that finding it in the palette proves it came from the form.
const NEW_COLOUR = {
  nameAr: "أخضر النيل",
  nameEn: "Nile Green",
  hex: "#1B7F5A",
  pricePerPressLyd: "6.5",
  // Deliberately fractional: the field is metres and the column is integer millimetres, so a
  // part-roll is the value that would break on a float multiply (`lib/format/length`).
  rollMetres: "12.5",
} as const;

// The sections the customer's editor already anchors for accessibility. Addressing panels by
// `aria-labelledby` rather than by heading text keeps the spec stable across a re-wording.
const STYLE_PANEL = 'section[aria-labelledby="style-picker-heading"]';
const COLOUR_PANEL = 'section[aria-labelledby="stole-picker-heading"]';
const METHOD_PANEL = 'section[aria-labelledby="method-heading"]';
const VINYL_PANEL = 'section[aria-labelledby="vinyl-heading"]';

/** The rows the admin API holds — read back to assert what was *stored*, not what was typed. */
type AdminVinylColor = {
  id: number;
  name_ar: string;
  name_en: string;
  hex: string;
  stock_length_mm: number;
  is_active: boolean;
};

/**
 * Open the editor with the vinyl palette on screen.
 *
 * The palette only mounts once vinyl is the *selected* method (`ConfiguratorView`), and whether a
 * stole permits vinyl at all is `allowed_methods` on the fabric — shop data (§5.1, Rule 4). So this
 * names no colour: it tries the cuts and colours the API actually offers until one of them makes
 * the vinyl method selectable. The **method** is named, which Rule 4 permits — `PrintMethod` is a
 * structural enum (Q10), and a spec about the vinyl screen has to be able to say "vinyl".
 */
async function openVinylPalette(page: import("@playwright/test").Page): Promise<void> {
  await page.goto(`/${LOCALE}/configure`);
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.locator(`${STYLE_PANEL} button`).first()).toBeVisible();
  await page.locator(`${STYLE_PANEL} button`).first().click();

  const vinylMethod = page
    .locator(METHOD_PANEL)
    .getByRole("button", { name: t(LOCALE, "Configurator.method.vinyl") });
  const colours = page.locator(`${COLOUR_PANEL} button:not([disabled])`);

  const available = await colours.count();
  for (let index = 0; index < available; index += 1) {
    await colours.nth(index).click();
    await expect(page.locator("canvas[aria-label]")).toBeVisible();
    if (await vinylMethod.isEnabled()) {
      await vinylMethod.click();
      await expect(page.locator(VINYL_PANEL)).toBeVisible();
      return;
    }
  }
  throw new Error("e2e: no stole the shop offers permits vinyl, so the palette cannot be reached");
}

test("an admin adds a vinyl colour and it reaches the customer's palette", async ({ page }) => {
  await test.step("the configurator inventory screen opens RTL, guarded", async () => {
    await signInAsAdmin(page, LOCALE);
    await page.getByRole("link", { name: t(LOCALE, "Admin.configuratorNav") }).click();
    await expect(page).toHaveURL(new RegExp(`/${LOCALE}/admin/configurator/vinyl$`));
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminConfigurator.vinylTitle") }),
    ).toBeVisible();
  });

  await test.step("the shop fills in a new colour", async () => {
    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.newVinyl") }).click();
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameAr")).fill(NEW_COLOUR.nameAr);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameEn")).fill(NEW_COLOUR.nameEn);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.hex")).fill(NEW_COLOUR.hex);
    await page
      .getByLabel(t(LOCALE, "AdminConfigurator.pricePerPress"))
      .fill(NEW_COLOUR.pricePerPressLyd);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.stockLength")).fill(NEW_COLOUR.rollMetres);

    // The finish vocabulary is the platform's, so the spec takes whichever option the select
    // offers rather than naming one (Rule 4).
    const finish = page.getByLabel(t(LOCALE, "AdminConfigurator.finish"));
    const firstFinish = await finish.locator("option").first().getAttribute("value");
    if (!firstFinish) throw new Error("e2e: the finish select offered no options");
    await finish.selectOption(firstFinish);

    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.create") }).click();
  });

  await test.step("it is stored as the shop entered it — metres in, millimetres on the row", async () => {
    // The row landing in the table is what says the mutation finished; assert it before reading
    // the API, so this is not a race against the request the click started.
    await expect(page.getByRole("cell", { name: NEW_COLOUR.nameAr })).toBeVisible();

    // Then read the API's own bytes rather than the table just rendered: the claim is about what
    // was *saved*. 12.5 m is exactly 12500 mm — the assertion that the conversion is integer-exact
    // rather than a float multiply that lands near it.
    const colours = await getApiJson<AdminVinylColor[]>(page, "/admin/configurator/vinyl-colors");
    const saved = colours.find((colour) => colour.name_en === NEW_COLOUR.nameEn);
    expect(saved, "the new colour is not in the admin inventory").toBeDefined();
    expect(saved?.name_ar).toBe(NEW_COLOUR.nameAr);
    expect(saved?.stock_length_mm).toBe(12_500);
    expect(saved?.is_active).toBe(true);
  });

  await test.step("the customer's editor offers the swatch — no code change, no restart", async () => {
    await openVinylPalette(page);
    // A swatch's accessible name is the colour's own name in the active locale
    // (`VinylPalette.tsx`). It is in stock, so it must not be disabled — the §5.1 rule the roll
    // length feeds, and the reason the restocking field is the one that matters.
    const swatch = page.locator(VINYL_PANEL).getByRole("button", { name: NEW_COLOUR.nameAr });
    await expect(swatch).toBeVisible();
    await expect(swatch).toBeEnabled();
  });

  await test.step("retiring it takes the swatch back out of the palette", async () => {
    await page.goto(`/${LOCALE}/admin/configurator/vinyl`);
    const row = page.getByRole("row", { name: new RegExp(NEW_COLOUR.nameAr) });
    await row.getByRole("button", { name: t(LOCALE, "AdminConfigurator.retire") }).click();
    // Soft-delete, never a hard one: the row stays, marked retired, because a placed design
    // resolves its vinyl colours by id.
    await expect(row.getByText(t(LOCALE, "AdminConfigurator.inactive"))).toBeVisible();

    await openVinylPalette(page);
    await expect(
      page.locator(VINYL_PANEL).getByRole("button", { name: NEW_COLOUR.nameAr }),
    ).toHaveCount(0);
  });
});
