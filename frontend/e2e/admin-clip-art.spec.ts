import path from "node:path";

import { expect, test } from "@playwright/test";

import { signInAsAdmin } from "./fixtures/admin";
import { getApiJson, waitForApiJson, type SavedDesign } from "./fixtures/api";
import { t } from "./fixtures/messages";

// **The shop adds design assets and the storefront changes, with no deploy** (phase-7 T14d).
//
// The last two of §11's five configurator-inventory screens, walked as one spec because they make
// one claim: clip art and templates are the two things §5.7 says a customer designs *with*, and
// until T14d neither could be put there by anyone but an engineer with an HTTP client. §15 states
// that promise about a stole colour; it is the same promise, and this asserts it end to end for
// both — the mark and the template do not exist, the shop creates them, the customer's editor
// offers them, the shop retires them and the editor stops.
//
// Run in `ar`, the default locale.
//
// **Two things this spec is careful about.**
//
// *The clip-art assertions are about geometry, not a file.* An SVG is an executable document, so
// nothing uploaded here is stored: the server reduces it to closed contours in millimetres and
// discards the document. A spec that checked a stored URL would be asserting the opposite of what
// the platform does, so what is read back is the path data, its millimetre extents and the content
// hash — and the refusal case asserts a *specific* code (§13.1), because "we could not use that"
// with no reason is how an admin ends up re-exporting the same broken file three times.
//
// *The template is promoted from a design this spec really made*, in the editor, with the mark it
// just uploaded on the canvas. That is the whole point of the shape the backend chose: the admin
// names a **design id**, never a canvas (Rule 3), and the server copies and re-validates that row.
// A fixture design injected over the API would skip the one step the design is there to prove.
//
// **What this spec may not do.** Rule 4 — it names no seeded stole, colour, method or category; the
// only inventory it names is the inventory it creates. Rule 2 — no prices are asserted anywhere.
// Rule 1 — nothing here treats a canvas as a print file.

const LOCALE = "ar";

// The mark this spec uploads, and the drawing it uploads for it. Named distinctively enough that
// finding it in the customer's picker proves it arrived rather than matched something seeded.
const NEW_MARK = {
  nameAr: "قبعة التخرج التجريبية",
  nameEn: "Harness Mortarboard",
  category: "Harness",
  file: path.join(__dirname, "fixtures", "artwork", "mortarboard.svg"),
} as const;

// Valid artwork with its lettering still live — the mistake an admin actually makes. It must be
// refused, and refused with the code that names the fix.
const LIVE_TEXT_FILE = path.join(__dirname, "fixtures", "artwork", "live-text.svg");

const NEW_TEMPLATE = {
  nameAr: "قالب التخرج التجريبي",
  nameEn: "Harness Graduation",
  category: "Harness",
} as const;

// The section anchors the configurator's tools carry for accessibility — addressed by
// `aria-labelledby` rather than heading text, as the other specs do.
const STYLE_PANEL = 'section[aria-labelledby="style-picker-heading"]';
const COLOUR_PANEL = 'section[aria-labelledby="stole-picker-heading"]';
const CLIP_ART_PANEL = 'section[aria-labelledby="clip-art-heading"]';
const TEMPLATE_PANEL = 'section[aria-labelledby="template-picker-heading"]';
const ACTIONS_PANEL = 'section[aria-labelledby="design-actions-heading"]';

/** The admin rows, read back to assert what was stored rather than what was typed. */
type AdminClipArt = {
  id: number;
  name_ar: string;
  name_en: string;
  category: string;
  svg_path: string;
  view_width_mm: number;
  view_height_mm: number;
  content_sha256: string;
  is_active: boolean;
};

type AdminTemplate = {
  id: number;
  name_ar: string;
  category: string;
  stole_base_id: number;
  method: string;
  canvas_json: { objects?: unknown[] };
  is_active: boolean;
};

/** Open the editor on the first cut and colour the shop offers, with the canvas mounted. */
async function openEditor(page: import("@playwright/test").Page): Promise<void> {
  await page.goto(`/${LOCALE}/configure`);
  await expect(page.locator(`${STYLE_PANEL} button`).first()).toBeVisible();
  await page.locator(`${STYLE_PANEL} button`).first().click();
  // A colour the chosen cut has no matrix cell for renders disabled rather than hidden (§5.1), so
  // `:not([disabled])` is the availability rule as the UI states it.
  await page.locator(`${COLOUR_PANEL} button:not([disabled])`).first().click();
  await expect(page.locator("canvas[aria-label]")).toBeVisible();
}

/** The customer's clip-art picker, narrowed to this spec's mark by the search box. */
function markInPicker(page: import("@playwright/test").Page) {
  return page.locator(CLIP_ART_PANEL).getByRole("button", {
    name: t(LOCALE, "Configurator.clipArt.insertLabel", {
      name: NEW_MARK.nameAr,
    }),
  });
}

/** The customer's template picker, narrowed to this spec's template. */
function templateInPicker(page: import("@playwright/test").Page) {
  return page.locator(TEMPLATE_PANEL).getByRole("button", {
    name: t(LOCALE, "Configurator.templates.loadLabel", {
      name: NEW_TEMPLATE.nameAr,
    }),
  });
}

/** Search the clip-art picker and wait for the debounced request to settle. */
async function searchClipArt(page: import("@playwright/test").Page, term: string): Promise<void> {
  const searched = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/configurator/clip-art" && response.ok(),
  );
  await page
    .locator(CLIP_ART_PANEL)
    .getByLabel(t(LOCALE, "Configurator.clipArt.searchPlaceholder"))
    .fill(term);
  await searched;
}

test("the shop adds clip art and a template, and the customer's editor offers both", async ({
  page,
}) => {
  await test.step("neither exists yet, so the editor cannot offer them", async () => {
    await openEditor(page);
    // The negative half is what makes the positive one mean something. Both pickers are on screen
    // and neither holds what this spec is about to create.
    await expect(templateInPicker(page)).toHaveCount(0);
    await searchClipArt(page, NEW_MARK.nameAr);
    await expect(markInPicker(page)).toHaveCount(0);
  });

  await test.step("the shop reaches the clip-art screen from the admin bar", async () => {
    await signInAsAdmin(page, LOCALE);
    await page.getByRole("link", { name: t(LOCALE, "Admin.configuratorNav") }).click();
    await page.getByRole("link", { name: t(LOCALE, "AdminConfigurator.clipArtNav") }).click();
    await expect(page).toHaveURL(new RegExp(`/${LOCALE}/admin/configurator/clip-art$`));
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminConfigurator.clipArt.title") }),
    ).toBeVisible();
  });

  await test.step("artwork with live text is refused, and the refusal names the fix", async () => {
    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.clipArt.new") }).click();
    await page
      .getByLabel(t(LOCALE, "AdminConfigurator.clipArt.file"))
      .setInputFiles(LIVE_TEXT_FILE);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameAr")).fill("مرفوض");
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameEn")).fill("Rejected");
    await page.getByLabel(t(LOCALE, "AdminConfigurator.clipArt.category")).fill(NEW_MARK.category);
    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.clipArt.create") }).click();

    // §13.1: the specific code, not `errors.generic`. The whole point of one code per cause is that
    // the admin is told to convert the text to outlines rather than to try again.
    //
    // Scoped to the form: Next renders a permanently-empty `role="alert"` route announcer on every
    // page, so a bare `getByRole("alert")` is two elements on any screen in this app.
    await expect(page.locator("form").getByRole("alert")).toHaveText(
      t(LOCALE, "AdminConfigurator.errors.admin_clip_art_unsupported_element"),
    );
  });

  await test.step("the shop uploads a mark that is outlines all the way down", async () => {
    await page.getByLabel(t(LOCALE, "AdminConfigurator.clipArt.file")).setInputFiles(NEW_MARK.file);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameAr")).fill(NEW_MARK.nameAr);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameEn")).fill(NEW_MARK.nameEn);
    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.clipArt.create") }).click();

    await expect(page.getByRole("cell", { name: NEW_MARK.nameAr })).toBeVisible();
  });

  const mark =
    await test.step("the row holds geometry, not the file that was uploaded", async (): Promise<AdminClipArt> => {
      const marks = await getApiJson<AdminClipArt[]>(page, "/admin/configurator/clip-art");
      const saved = marks.find((candidate) => candidate.name_ar === NEW_MARK.nameAr);
      expect(saved, "the uploaded mark is not in the admin inventory").toBeDefined();
      const row = saved as AdminClipArt;

      expect(row.category).toBe(NEW_MARK.category);
      expect(row.is_active).toBe(true);
      // Path data, normalised to millimetres and closed — never a filename and never a URL. This is
      // the assertion that says the uploaded document was discarded rather than kept somewhere it
      // could later be served.
      expect(row.svg_path).toMatch(/^M/);
      expect(row.svg_path).toContain("Z");
      expect(row.svg_path).not.toContain("<");
      expect(row.svg_path.toLowerCase()).not.toContain("svg");
      // Its extent in whole millimetres (§5.4's "1 canvas unit = 1 mm"), and its identity hash —
      // the same role `DesignFont.file_sha256` plays for a face.
      expect(Number.isInteger(row.view_width_mm) && row.view_width_mm > 0).toBe(true);
      expect(Number.isInteger(row.view_height_mm) && row.view_height_mm > 0).toBe(true);
      expect(row.content_sha256).toMatch(/^[0-9a-f]{64}$/);
      return row;
    });

  const design =
    await test.step("the customer's editor offers the mark, and a design is built with it", async (): Promise<SavedDesign> => {
      await openEditor(page);
      await searchClipArt(page, NEW_MARK.nameAr);
      // Searchable (§5.7 — "searchable SVG library"), which is how a customer would actually reach
      // it once the shop has more than a screenful.
      await expect(markInPicker(page)).toBeVisible();

      // Inserting goes through the imperative canvas controller (Rule 6). The design is then saved,
      // and the id comes off the API's own response rather than being scraped off the page.
      await markInPicker(page).click();
      const created = waitForApiJson<SavedDesign>(page, "POST", "/designs");
      await page
        .locator(ACTIONS_PANEL)
        .getByRole("button", { name: t(LOCALE, "Configurator.actions.save") })
        .click();
      const saved = await created;
      await expect(page.getByText(t(LOCALE, "Configurator.actions.saved"))).toBeVisible();
      return saved;
    });

  await test.step("the shop promotes that design to a template", async () => {
    await page.goto(`/${LOCALE}/admin/configurator/templates`);
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminConfigurator.templates.title") }),
    ).toBeVisible();

    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.templates.new") }).click();
    // Pasted the way an admin really would: the whole editor address, not a bare id typed out by
    // hand. The form pulls the id out of it.
    await page
      .getByLabel(t(LOCALE, "AdminConfigurator.templates.source"))
      .fill(`${page.url().replace(/\/admin.*$/, "")}/configure?design=${design.id}`);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameAr")).fill(NEW_TEMPLATE.nameAr);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.nameEn")).fill(NEW_TEMPLATE.nameEn);
    await page
      .getByLabel(t(LOCALE, "AdminConfigurator.templates.category"))
      .fill(NEW_TEMPLATE.category);
    await page
      .getByRole("button", { name: t(LOCALE, "AdminConfigurator.templates.create") })
      .click();

    await expect(page.getByRole("cell", { name: NEW_TEMPLATE.nameAr })).toBeVisible();
  });

  await test.step("the template carries a server-side copy of that design", async () => {
    const templates = await getApiJson<AdminTemplate[]>(page, "/admin/configurator/templates");
    const saved = templates.find((candidate) => candidate.name_ar === NEW_TEMPLATE.nameAr);
    expect(saved, "the promoted template is not in the admin library").toBeDefined();
    const row = saved as AdminTemplate;

    // Rule 3: the form posted an **id**, and the stole, the method and the canvas were read off the
    // source row by the server. Asserting they match the design is asserting that nothing the
    // browser typed decided them.
    expect(row.stole_base_id).toBe(design.stole_base_id);
    expect(row.method).toBe(design.method);
    expect(row.category).toBe(NEW_TEMPLATE.category);
    expect(row.is_active).toBe(true);
    // The copied canvas holds the mark that was inserted — by id, because a placed mark carries
    // only a `clipArtId` and the server re-resolves this row's geometry at every quote and render.
    expect(JSON.stringify(row.canvas_json)).toContain(String(mark.id));
  });

  await test.step("the customer is offered the template", async () => {
    await openEditor(page);
    await expect(templateInPicker(page)).toBeVisible();
  });

  await test.step("retiring the template takes it out of the editor and keeps the row", async () => {
    await page.goto(`/${LOCALE}/admin/configurator/templates`);
    const row = page.getByRole("row", { name: new RegExp(NEW_TEMPLATE.nameAr) });
    await row.getByRole("button", { name: t(LOCALE, "AdminConfigurator.retire") }).click();
    await expect(row.getByText(t(LOCALE, "AdminConfigurator.inactive"))).toBeVisible();

    const templates = await getApiJson<AdminTemplate[]>(page, "/admin/configurator/templates");
    // Soft-delete: still a row, no longer offered.
    expect(
      templates.find((candidate) => candidate.name_ar === NEW_TEMPLATE.nameAr)?.is_active,
    ).toBe(false);

    await openEditor(page);
    await expect(templateInPicker(page)).toHaveCount(0);
  });

  await test.step("retiring the mark takes it out of the picker and keeps the row", async () => {
    await page.goto(`/${LOCALE}/admin/configurator/clip-art`);
    const row = page.getByRole("row", { name: new RegExp(NEW_MARK.nameAr) });
    await row.getByRole("button", { name: t(LOCALE, "AdminConfigurator.retire") }).click();
    await expect(row.getByText(t(LOCALE, "AdminConfigurator.inactive"))).toBeVisible();

    const marks = await getApiJson<AdminClipArt[]>(page, "/admin/configurator/clip-art");
    // Never a hard delete: the design saved above still names this mark by id, and the server has
    // to resolve its geometry to quote, proof and print that design (Rule 3).
    expect(marks.find((candidate) => candidate.name_ar === NEW_MARK.nameAr)?.is_active).toBe(false);

    await openEditor(page);
    await searchClipArt(page, NEW_MARK.nameAr);
    await expect(markInPicker(page)).toHaveCount(0);
  });
});
