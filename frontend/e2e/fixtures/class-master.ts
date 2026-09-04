import { expect, type Page } from "@playwright/test";

import { waitForApiJson } from "./api";
import { t } from "./messages";

// Building a §7 **master** — a design with one text object marked as a personalised field — and
// opening its class list. Extracted from `class-table.spec.ts` at T14, when the class-link spec
// needed the same twenty-step setup: a master is the precondition of every §7 surface, and two
// copies of it would drift the moment the editor's controls move.
//
// **Nothing here names a stole, a colour, a print method or a field key** (Rule 4). The stole comes
// from whatever the shop has seeded, and the field key is invented by the spec and typed into the
// editor, because a key is the customer's own word — there is no list of them anywhere in the
// product and a fixture that assumed one would be asserting a rule the code does not have.

export const LOCALE = "ar";

// The field the master carries. Any key matching the editor's syntax would do; the point is that
// the spec chooses it and the whole flow — column heading, cell label, warning text — follows.
export const FIELD_KEY = "name";

// Panels addressed by the `aria-labelledby` anchors they already carry, as in configurator.spec.ts.
const STYLE_PANEL = 'section[aria-labelledby="style-picker-heading"]';
const COLOUR_PANEL = 'section[aria-labelledby="stole-picker-heading"]';
const VINYL_PANEL = 'section[aria-labelledby="vinyl-heading"]';
const SUBLIMATION_PANEL = 'section[aria-labelledby="sublimation-heading"]';
const TEXT_PANEL = 'section[aria-labelledby="text-tool-heading"]';
const ACTIONS_PANEL = 'section[aria-labelledby="design-actions-heading"]';

// Sixty graduates, three of whom the representative has not been given a name for yet.
//
// **Why blanks and not names that overflow the panel.** An empty cell is a verdict the server
// reaches from the row alone — `personalization.row_field_empty`, one of the four §7 item 3 checks
// — so it is the same answer on any stole the shop has seeded, in any font, at any
// `configurator.min_text_height_mm`. An *overflowing* name is a verdict about harfbuzz advances
// against a particular panel's run length, and a browser spec that hardcoded a string long enough
// to overflow would be encoding today's fonts and today's platen into a selector. §15's "three that
// overflow" is measured against the real thing in T16, where that acceptance belongs.
// The master's placeholder: the pool's alef-initial name, which is the glyph the phase-7 T1
// placement fix exists for. See `openClassList` below.
export const ALEF_SAMPLE = "إبراهيم";

export const NAME_POOL = [
  "سارة المبروك",
  "محمد الفيتوري",
  "خديجة بن عيسى",
  "عبد الرحمن الزوي",
  "فاطمة القذافي",
  "يوسف الترهوني",
  "عائشة المصراتي",
  "إبراهيم الشريف",
  "مريم العبيدي",
  "أحمد بن سعيد",
];

/** What `POST /personalization-sets` answers. Only the field the callers read back. */
export type CreatedSet = { id: string };

/**
 * Draw a master with one marked personalisation field and open its class list.
 *
 * Positional selection throughout (Rule 4): the first style, the first *enabled* colour, and
 * whichever colour tool the rule engine put on screen. The colour matters — the text tool's default
 * fill is not a stocked vinyl colour, so a design drawn before one is chosen is unpriceable and the
 * editor refuses to save it (the trap T11 recorded).
 *
 * Returns the id of the set the button created, lifted from the response bytes rather than the URL,
 * so the assertion that follows is about what the server made.
 */
export async function openClassList(page: Page): Promise<string> {
  await page.goto(`/${LOCALE}/configure`);
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");

  await page.locator(`${STYLE_PANEL} button`).first().click();
  await page.locator(`${COLOUR_PANEL} button:not([disabled])`).first().click();
  await expect(page.locator("canvas[aria-label]")).toBeVisible();

  const swatch = page.locator(`${VINYL_PANEL} button:not([disabled])`).first();
  const hexPicker = page.locator(`${SUBLIMATION_PANEL} input[type="color"]`);
  await expect(swatch.or(hexPicker).first()).toBeVisible();
  if (await swatch.isVisible()) await swatch.click();

  const textPanel = page.locator(TEXT_PANEL);
  await textPanel.getByRole("button", { name: t(LOCALE, "Configurator.textTool.addText") }).click();
  await expect(textPanel.getByLabel(t(LOCALE, "Configurator.textTool.size"))).toBeVisible();
  // **The sample is deliberately the alef-initial name, and that is the phase-7 T1 regression
  // guard.** This used to type a name chosen to avoid one, working around the defect: the editor
  // reserved a text object's cross axis as a height measured *down from its pivot* while the
  // renderer inks a band offset from it, so at the default placement a tall glyph landed 0.1 mm past
  // the platen edge and saving the design was refused. Typing «إبراهيم» here means the save below —
  // and therefore the whole class flow — fails in a browser if `crossAxisBand` ever regresses.
  //
  // The sample being one word does not constrain the class list: a row's fit is measured against
  // the **panel's run length**, not against the master's placeholder box, so «سارة المبروك» below
  // fits a field whose sample is «إبراهيم» (Phase-6 T3).
  await page.keyboard.type(ALEF_SAMPLE, { delay: 20 });
  await page.keyboard.press("Escape");

  // §7 item 1 — the mark that makes this design a master. The key goes through the editor's own
  // control (T10), which writes it onto the Fabric object; the server then reads the master's
  // fields off the *saved canvas*, never off anything this spec sends (Rule 3).
  await textPanel.getByLabel(t(LOCALE, "Configurator.textTool.fieldNew")).fill(FIELD_KEY);
  await textPanel
    .getByRole("button", { name: t(LOCALE, "Configurator.textTool.markField"), exact: true })
    .click();

  // The class-list button exists only once the design carries a field, so its appearance is itself
  // the assertion that the mark reached the store on the debounced canvas → store push.
  const classListButton = page
    .locator(ACTIONS_PANEL)
    .getByRole("button", { name: t(LOCALE, "Configurator.actions.classList") });
  await expect(classListButton).toBeVisible();

  const created = waitForApiJson<CreatedSet>(page, "POST", "/personalization-sets");
  await classListButton.click();
  const set = await created;

  await expect(page).toHaveURL(new RegExp(`/${LOCALE}/configure/class/${set.id}$`));
  await expect(
    page.getByRole("heading", { name: t(LOCALE, "Personalization.title") }),
  ).toBeVisible();
  return set.id;
}

/** Paste a whole column into one cell, the way a class representative's clipboard delivers it. */
export async function pasteColumn(page: Page, values: string[]): Promise<void> {
  const firstCell = page.getByLabel(
    t(LOCALE, "Personalization.cellLabel", { field: FIELD_KEY, row: "1" }),
  );
  await expect(firstCell).toBeVisible();
  await firstCell.evaluate((element, text) => {
    const transfer = new DataTransfer();
    transfer.setData("text/plain", text);
    element.dispatchEvent(
      new ClipboardEvent("paste", { clipboardData: transfer, bubbles: true, cancelable: true }),
    );
  }, values.join("\n"));
}
