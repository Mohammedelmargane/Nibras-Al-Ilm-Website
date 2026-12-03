import { expect, test } from "@playwright/test";

import { signInAsAdmin } from "./fixtures/admin";
import { getApiJson } from "./fixtures/api";
import { t } from "./fixtures/messages";

// **§15's "no code deployment" claim for the thing it is actually written about** (phase-7 T14b).
//
// > Adding a new stole colour to the database changes the UI with no code deployment.
//
// T14a proved that sentence for vinyl, which is the §11 *restocking* surface. This is the stole
// itself, and it takes three screens rather than one, because a stole is a **colour cut in a
// style**: the fabric, the cut and the pair that makes them purchasable are three resources, and a
// colour with no pair reaches no customer at all. So the loop asserted here runs all three — a cut
// is described with its print areas, a fabric is added, the two are paired at a price — and then
// the customer's editor offers exactly that cut in exactly that colour, with nothing in between but
// the running system.
//
// Run in `ar`, the default locale, with `dir="rtl"` asserted: the dashboard is a day-one Arabic
// surface, not a later localisation pass (Rule 5).
//
// **What this spec may not do.** Rule 2 — it types a price and never asserts one; what a stole
// costs is the server's arithmetic and pytest's business. Rule 4 — it names no seeded colour,
// fabric or cut, and reads the panel vocabulary off the selects' own options rather than spelling
// a role or a wrapping policy here. Rule 5 — every selector is a message key through `t()`.

const LOCALE = "ar";

// The cut and the fabric this spec creates. Safe to invent because the spec creates the rows it
// later looks for; distinctive enough that finding them in the editor proves they came from these
// forms. The measurements are this spec's own garment, not the shop's.
const NEW_STYLE = {
  code: "E2E_TWO_PANEL",
  nameAr: "طراز الاختبار",
  nameEn: "Harness Cut",
  firstWidthMm: "220",
  firstHeightMm: "1500",
  secondWidthMm: "400",
  secondHeightMm: "420",
  gapMm: "30",
  // The re-cut, applied after creation while no design references the style.
  recutWidthMm: "240",
} as const;

const NEW_COLOUR = {
  nameAr: "أزرق الاختبار",
  nameEn: "Harness Blue",
  hex: "#1F3A93",
  fabricTypeAr: "قماش الاختبار",
} as const;

const NEW_STOLE = {
  priceLyd: "85",
  stockQty: "12",
} as const;

const STYLE_PANEL = 'section[aria-labelledby="style-picker-heading"]';
const COLOUR_PANEL = 'section[aria-labelledby="stole-picker-heading"]';

/** The admin rows, read back to assert what was *stored* rather than what was typed. */
type AdminStolePanel = { position: number; role: string; print_area_width_mm: number };
type AdminStoleStyle = {
  id: number;
  code: string;
  name_ar: string;
  panel_gap_mm: number;
  is_active: boolean;
  panels: AdminStolePanel[];
};
type AdminStoleColour = { id: number; name_ar: string; hex: string; is_active: boolean };
type AdminStole = { id: number; stole_colour_id: number; stole_style_id: number };

test("an admin describes a cut, adds a fabric, pairs them — and the editor offers the stole", async ({
  page,
}) => {
  await test.step("the configurator section opens RTL, guarded", async () => {
    await signInAsAdmin(page, LOCALE);
    await page.getByRole("link", { name: t(LOCALE, "Admin.configuratorNav") }).click();
    await page.getByRole("link", { name: t(LOCALE, "AdminConfigurator.stoleStylesNav") }).click();
    await expect(page).toHaveURL(new RegExp(`/${LOCALE}/admin/configurator/stole-styles$`));
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminConfigurator.stoleStyles.title") }),
    ).toBeVisible();
  });

  await test.step("a new cut is described, with two print areas", async () => {
    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.stoleStyles.new") }).click();
    await page.getByLabel(t(LOCALE, "AdminConfigurator.stoleStyles.code")).fill(NEW_STYLE.code);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameAr")).fill(NEW_STYLE.nameAr);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameEn")).fill(NEW_STYLE.nameEn);

    // Each print area is its own group, so a field belongs to a named area rather than to a
    // position in the document.
    const firstPanel = page.getByRole("group", {
      name: t(LOCALE, "AdminConfigurator.stoleStyles.panelHeading", { position: "1" }),
    });
    await firstPanel
      .getByLabel(t(LOCALE, "AdminConfigurator.stoleStyles.widthLabel"))
      .fill(NEW_STYLE.firstWidthMm);
    await firstPanel
      .getByLabel(t(LOCALE, "AdminConfigurator.stoleStyles.heightLabel"))
      .fill(NEW_STYLE.firstHeightMm);

    await page
      .getByRole("button", { name: t(LOCALE, "AdminConfigurator.stoleStyles.addPanel") })
      .click();
    const secondPanel = page.getByRole("group", {
      name: t(LOCALE, "AdminConfigurator.stoleStyles.panelHeading", { position: "2" }),
    });
    await secondPanel
      .getByLabel(t(LOCALE, "AdminConfigurator.stoleStyles.widthLabel"))
      .fill(NEW_STYLE.secondWidthMm);
    await secondPanel
      .getByLabel(t(LOCALE, "AdminConfigurator.stoleStyles.heightLabel"))
      .fill(NEW_STYLE.secondHeightMm);

    // A second area added to a cut that already has one must not repeat the first's place on the
    // garment — the identity a design's content is carried across a style change by. The form
    // picks an unused one; assert it did rather than naming a role here (Rule 4).
    const roleOf = (panel: typeof firstPanel) =>
      panel.getByLabel(t(LOCALE, "AdminConfigurator.stoleStyles.roleLabel")).inputValue();
    expect(await roleOf(secondPanel)).not.toBe(await roleOf(firstPanel));

    await page.getByLabel(t(LOCALE, "AdminConfigurator.stoleStyles.gap")).fill(NEW_STYLE.gapMm);
    await page
      .getByRole("button", { name: t(LOCALE, "AdminConfigurator.stoleStyles.create") })
      .click();
    await expect(page.getByRole("cell", { name: NEW_STYLE.nameAr })).toBeVisible();
  });

  await test.step("it is stored as two ordered print areas at the millimetres typed", async () => {
    const styles = await getApiJson<AdminStoleStyle[]>(page, "/admin/configurator/stole-styles");
    const saved = styles.find((style) => style.code === NEW_STYLE.code);
    expect(saved, "the new cut is not in the admin inventory").toBeDefined();
    expect(saved?.name_ar).toBe(NEW_STYLE.nameAr);
    expect(saved?.panel_gap_mm).toBe(30);
    // Two areas, positioned by the order the form listed them — never client-supplied.
    expect(saved?.panels.map((panel) => panel.position)).toEqual([0, 1]);
    expect(saved?.panels.map((panel) => panel.print_area_width_mm)).toEqual([220, 400]);
  });

  await test.step("the cut can be re-cut while no design uses it", async () => {
    const row = page.getByRole("row", { name: new RegExp(NEW_STYLE.nameAr) });
    await row
      .getByRole("button", { name: t(LOCALE, "AdminConfigurator.stoleStyles.editPanels") })
      .click();
    await page
      .getByRole("group", {
        name: t(LOCALE, "AdminConfigurator.stoleStyles.panelHeading", { position: "1" }),
      })
      .getByLabel(t(LOCALE, "AdminConfigurator.stoleStyles.widthLabel"))
      .fill(NEW_STYLE.recutWidthMm);
    await page
      .getByRole("button", { name: t(LOCALE, "AdminConfigurator.stoleStyles.savePanels") })
      .click();
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminConfigurator.stoleStyles.panelsEditTitle") }),
    ).toHaveCount(0);

    const styles = await getApiJson<AdminStoleStyle[]>(page, "/admin/configurator/stole-styles");
    const saved = styles.find((style) => style.code === NEW_STYLE.code);
    // Replaced whole, not merged: still two areas, the first one re-measured.
    expect(saved?.panels.map((panel) => panel.print_area_width_mm)).toEqual([240, 400]);
  });

  await test.step("a new fabric colour is added", async () => {
    await page.getByRole("link", { name: t(LOCALE, "AdminConfigurator.stoleColoursNav") }).click();
    await page
      .getByRole("button", { name: t(LOCALE, "AdminConfigurator.stoleColours.new") })
      .click();
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameAr")).fill(NEW_COLOUR.nameAr);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameEn")).fill(NEW_COLOUR.nameEn);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.hex")).fill(NEW_COLOUR.hex);
    await page
      .getByLabel(t(LOCALE, "AdminConfigurator.stoleColours.fabricType"))
      .fill(NEW_COLOUR.fabricTypeAr);

    // Every press the platform knows about, read off the form's own checkboxes rather than named
    // here: which methods exist is the platform's vocabulary, which ones a fabric takes is the
    // shop's data (Rule 4).
    const methods = page
      .getByRole("group", { name: t(LOCALE, "AdminConfigurator.stoleColours.methods") })
      .getByRole("checkbox");
    const offered = await methods.count();
    expect(offered, "the fabric form offered no print method").toBeGreaterThan(0);
    for (let index = 0; index < offered; index += 1) {
      await methods.nth(index).check();
    }

    await page
      .getByRole("button", { name: t(LOCALE, "AdminConfigurator.stoleColours.create") })
      .click();
    await expect(page.getByRole("cell", { name: NEW_COLOUR.nameAr })).toBeVisible();
  });

  await test.step("the fabric alone reaches no customer — it has no pair yet", async () => {
    await page.goto(`/${LOCALE}/configure`);
    await expect(page.locator(`${STYLE_PANEL} button`).first()).toBeVisible();
    // The public read layer lists only dimensions that appear in a live pair, so neither the cut
    // nor the fabric is offered yet. This is the failure the screens' own copy warns about.
    await expect(page.locator(STYLE_PANEL).getByRole("button", { name: NEW_STYLE.nameAr })).toHaveCount(0);
    await expect(
      page.locator(COLOUR_PANEL).getByRole("button", { name: NEW_COLOUR.nameAr }),
    ).toHaveCount(0);
  });

  await test.step("pairing the two at a price is what puts a stole on sale", async () => {
    await page.goto(`/${LOCALE}/admin/configurator/stoles`);
    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.stoles.new") }).click();
    await page
      .getByLabel(t(LOCALE, "AdminConfigurator.stoles.colour"))
      .selectOption({ label: NEW_COLOUR.nameAr });
    await page
      .getByLabel(t(LOCALE, "AdminConfigurator.stoles.style"))
      .selectOption({ label: NEW_STYLE.nameAr });
    await page.getByLabel(t(LOCALE, "AdminConfigurator.stoles.basePrice")).fill(NEW_STOLE.priceLyd);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.stoles.stockQty")).fill(NEW_STOLE.stockQty);
    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.stoles.create") }).click();

    // The pair's row carries the two dimensions' names, which is what says the join landed.
    const row = page.getByRole("row", { name: new RegExp(NEW_COLOUR.nameAr) });
    await expect(row).toContainText(NEW_STYLE.nameAr);
  });

  await test.step("the customer's editor offers the cut in the colour — no code change", async () => {
    await page.goto(`/${LOCALE}/configure`);
    const style = page.locator(STYLE_PANEL).getByRole("button", { name: NEW_STYLE.nameAr });
    await expect(style).toBeVisible();
    await style.click();

    // A fabric the chosen cut is offered in is selectable; one it is not is shown greyed. This
    // colour has exactly one pair, and it is with this cut.
    const colour = page.locator(COLOUR_PANEL).getByRole("button", { name: NEW_COLOUR.nameAr });
    await expect(colour).toBeVisible();
    await expect(colour).toBeEnabled();
    await colour.click();
    await expect(page.locator("canvas[aria-label]")).toBeVisible();
  });

  await test.step("retiring the pair takes the stole back off sale", async () => {
    await page.goto(`/${LOCALE}/admin/configurator/stoles`);
    const row = page.getByRole("row", { name: new RegExp(NEW_COLOUR.nameAr) });
    await row.getByRole("button", { name: t(LOCALE, "AdminConfigurator.retire") }).click();
    // Soft-delete, never a hard one: designs and order items name a stole by id.
    await expect(row.getByText(t(LOCALE, "AdminConfigurator.inactive"))).toBeVisible();

    const stoles = await getApiJson<AdminStole[]>(page, "/admin/configurator/stoles");
    const colours = await getApiJson<AdminStoleColour[]>(
      page,
      "/admin/configurator/stole-colours",
    );
    const colour = colours.find((entry) => entry.name_ar === NEW_COLOUR.nameAr);
    expect(colour?.is_active, "retiring a pair must not retire its fabric").toBe(true);
    expect(stoles.some((stole) => stole.stole_colour_id === colour?.id)).toBe(true);

    await page.goto(`/${LOCALE}/configure`);
    await expect(page.locator(`${STYLE_PANEL} button`).first()).toBeVisible();
    await expect(
      page.locator(COLOUR_PANEL).getByRole("button", { name: NEW_COLOUR.nameAr }),
    ).toHaveCount(0);
  });
});
