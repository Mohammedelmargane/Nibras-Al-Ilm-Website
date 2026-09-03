import { expect, test, type Page, type Request } from "@playwright/test";

import { getApiJson, waitForApiJson } from "./fixtures/api";
import { t } from "./fixtures/messages";

// §7 items 2/3 in a browser: a class representative opens the table against a master they marked,
// fills it in, and sees which rows the workshop flagged and why.
//
// Run in **`ar`**, the default locale — this table's payload *is* Arabic text, and the names below
// are joined script laid out RTL in a table whose columns mirror with `dir`.
//
// **Nothing here names a stole, a colour, a print method or a field key** (Rule 4). The stole comes
// from whatever the shop has seeded, and the field key is invented by the spec and typed into the
// editor, because a key is the customer's own word — there is no list of them anywhere in the
// product and a spec that assumed one would be asserting a rule the code does not have.

const LOCALE = "ar";

// The field the master carries. Any key matching the editor's syntax would do; the point is that
// the spec chooses it and the whole flow — column heading, cell label, warning text — follows.
const FIELD_KEY = "name";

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
const NAME_POOL = [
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

const BLANK_ROWS = [10, 25, 40];
const CLASS_SIZE = 60;

// The pasted column, exactly as a representative's clipboard would hold it: one value per line,
// blanks included. Interior rather than trailing, because a trailing blank line is what a copied
// spreadsheet column always ends with and the table drops those — an empty row the person still
// has to fill in is kept, and flagged.
function classList(): string[] {
  return Array.from({ length: CLASS_SIZE }, (_, index) =>
    BLANK_ROWS.includes(index) ? "" : NAME_POOL[index % NAME_POOL.length],
  );
}

/** What the rows endpoint answers. Only the counts the spec reads back — not a mirror of the schema. */
type RowsResponse = { set_id: string; row_count: number; flagged_count: number };
type CreatedSet = { id: string };
type SetResponse = { id: string; row_count: number };

// A class list as a phone's spreadsheet app exports it: a header row naming the design's field,
// then one graduate per line. UTF-8 Arabic, because that is what the file will actually contain.
const IMPORT_NAMES = ["نور الدين قنة", "هدى بن حليم", "طارق الورفلي"];
const IMPORT_CSV = [FIELD_KEY, ...IMPORT_NAMES].join("\n");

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
async function openClassList(page: Page): Promise<string> {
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
  // **The sample must not begin with an alef, and that is a bug this spec is working around.**
  // At the editor's default placement for a new rotated text object on a side panel, the *ink* of a
  // tall initial glyph lands 0.1 mm past the platen edge — measured through the server's own
  // `measure_design`: «اسم» inks x=[-0.10, 66.25] against a panel of x=[0, 250], so it is refused
  // `design.object_out_of_bounds` while the wider «دفعة النور» (x=[17.45, 67.20]) is accepted. It
  // is a pre-existing editor defect, recorded in BUILD_STATE, and nothing to do with class lists —
  // so the sample here is a name that clears the edge, and the spec is honest about why.
  //
  // The sample being one word does not constrain the class list: a row's fit is measured against
  // the **panel's run length**, not against the master's placeholder box, so «سارة المبروك» below
  // fits a field whose sample is «سارة» (Phase-6 T3).
  await page.keyboard.type(NAME_POOL[0].split(" ")[0], { delay: 20 });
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
async function pasteColumn(page: Page, values: string[]): Promise<void> {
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

test("a representative pastes a class list and sees the rows the server flagged", async ({
  page,
}) => {
  // **Rule 2, asserted as an absence.** A personalised line's quantity is the row count and its
  // price is the PricingService's, so the class table must never ask for a quote — let alone
  // compute one. Every pricing request is collected from the moment the table opens, and the
  // expectation at the end is that there were none.
  //
  // Attached **after** the editor phase on purpose: `/configure` quotes on every edit, and it is
  // supposed to. What this catches is a price sneaking onto the *table*, which is the page that has
  // no business knowing one.
  const pricingRequests: string[] = [];

  const setId = await test.step("a marked master opens an empty class list", async () => {
    const id = await openClassList(page);
    page.on("request", (request) => {
      const path = new URL(request.url()).pathname;
      if (path.startsWith("/pricing")) pricingRequests.push(path);
    });
    await expect(
      page.getByText(t(LOCALE, "Personalization.summary.rows", { count: "0" })),
    ).toBeVisible();
    // The column heading is the customer's own key, read off the master by the server.
    await expect(page.getByRole("columnheader", { name: FIELD_KEY })).toBeVisible();
    return id;
  });

  await test.step("pasting sixty values fills sixty rows", async () => {
    await pasteColumn(page, classList());
    // The paste grew the table; nothing has been checked yet, because nothing has been saved and
    // this page does not measure anything itself.
    await expect(page.getByRole("textbox")).toHaveCount(CLASS_SIZE);
    await expect(page.getByText(t(LOCALE, "Personalization.rowUnchecked")).first()).toBeVisible();
  });

  await test.step("saving returns sixty rows with exactly three flagged", async () => {
    const stored = waitForApiJson<RowsResponse>(
      page,
      "PUT",
      `/personalization-sets/${setId}/rows`,
    );
    await page.getByRole("button", { name: t(LOCALE, "Personalization.save") }).click();
    const rows = await stored;

    // The §15 shape, asserted first against the server's own bytes…
    expect(rows.row_count).toBe(CLASS_SIZE);
    expect(rows.flagged_count).toBe(BLANK_ROWS.length);

    // …and then against the page, which must be showing those numbers rather than its own.
    await expect(
      page.getByText(
        t(LOCALE, "Personalization.summary.rows", { count: String(rows.row_count) }),
      ),
    ).toBeVisible();
    await expect(
      page.getByText(
        t(LOCALE, "Personalization.summary.flagged", { count: String(rows.flagged_count) }),
      ),
    ).toBeVisible();

    // The flags carry the **server's** reason. Three rows are marked unprintable, and the wording
    // is the message for `personalization.row_field_empty` — not a sentence this page composed
    // from noticing that a box was blank.
    await expect(
      page.getByText(t(LOCALE, "Personalization.rowIssues.severityError")),
    ).toHaveCount(BLANK_ROWS.length);
    await expect(
      page
        .getByText(
          t(LOCALE, "Personalization.rowIssues.personalization_row_field_empty", {
            field: FIELD_KEY,
          }),
        )
        .first(),
    ).toBeVisible();

    // An empty cell blocks the order (phase-6 Q9's second tier), and the header says so.
    await expect(page.getByText(t(LOCALE, "Personalization.summary.blocked"))).toBeVisible();
  });

  await test.step("a row's preview draws that graduate's name on its own surface", async () => {
    // §7 item 3's last clause. The preview is a **picture**, and the two things worth asserting
    // about it in a browser are that it really drew (the loading line is gone, which means the
    // whole path ran: the fonts settled, the substituted canvas enlivened and the §5.6 composite
    // was seated) and that drawing it wrote nothing anywhere (Rule 1 — a preview is never an input
    // to an order or an artefact).
    const writes: string[] = [];
    const collectWrites = (request: Request) => {
      if (request.method() === "GET") return;
      writes.push(`${request.method()} ${new URL(request.url()).pathname}`);
    };
    page.on("request", collectWrites);

    await page
      .getByRole("button", { name: t(LOCALE, "Personalization.preview.open") })
      .first()
      .click();

    const preview = page.locator('section[aria-labelledby="row-preview-heading"]');
    await expect(
      preview.getByRole("heading", { name: t(LOCALE, "Personalization.preview.title", { row: "1" }) }),
    ).toBeVisible();

    // Its own surface: a canvas that is not the editor's — this page has no editor on it at all.
    const surface = preview.getByRole("img", {
      name: t(LOCALE, "Personalization.preview.canvasLabel", { row: "1" }),
    });
    await expect(surface).toBeVisible();
    await expect(preview.getByText(t(LOCALE, "Personalization.preview.loading"))).toHaveCount(0);
    const drawn = await surface.evaluate(
      (element) => (element as HTMLCanvasElement).width > 0 && (element as HTMLCanvasElement).height > 0,
    );
    expect(drawn).toBe(true);

    page.off("request", collectWrites);
    expect(writes).toEqual([]);

    await page.getByRole("button", { name: t(LOCALE, "Personalization.preview.close") }).click();
    await expect(preview).toHaveCount(0);
  });

  await test.step("the table survives a reload", async () => {
    await page.reload();
    await expect(page.getByRole("textbox")).toHaveCount(CLASS_SIZE);
    await expect(
      page.getByText(
        t(LOCALE, "Personalization.summary.rows", { count: String(CLASS_SIZE) }),
      ),
    ).toBeVisible();
  });

  await test.step("an imported file is reviewed before it replaces anything", async () => {
    // §7 item 2's other way in. The file is never parsed in the browser — this hands the bytes to
    // the server, which decides the format from them (§13.6) and answers with a measured table.
    await page
      .getByLabel(t(LOCALE, "Personalization.import.choose"))
      .setInputFiles({
        name: "class.csv",
        mimeType: "text/csv",
        buffer: Buffer.from(IMPORT_CSV, "utf-8"),
      });

    // The review bar, and the file's three rows on screen in place of the sixty.
    await expect(page.getByText(t(LOCALE, "Personalization.import.reviewTitle"))).toBeVisible();
    await expect(page.getByText(IMPORT_NAMES[0])).toBeVisible();

    // **Q16, asserted at the boundary rather than at the wording.** While the preview is on
    // screen the set still holds the sixty rows it held before: an import that is being reviewed
    // has changed nothing, and the only way to prove that is to ask the server.
    const untouched = await getApiJson<SetResponse>(page, `/personalization-sets/${setId}`);
    expect(untouched.row_count).toBe(CLASS_SIZE);

    // Keeping it is the write, and it goes through the same one write path as inline entry.
    const committed = waitForApiJson<RowsResponse>(
      page,
      "PUT",
      `/personalization-sets/${setId}/rows`,
    );
    await page.getByRole("button", { name: t(LOCALE, "Personalization.import.commit") }).click();
    const rows = await committed;

    expect(rows.row_count).toBe(IMPORT_NAMES.length);
    expect(rows.flagged_count).toBe(0);
    await expect(page.getByRole("textbox")).toHaveCount(IMPORT_NAMES.length);
    // The blocking banner is gone with the empty rows that caused it.
    await expect(page.getByText(t(LOCALE, "Personalization.summary.blocked"))).toHaveCount(0);
  });

  await test.step("the class table never asks for a price", async () => {
    expect(pricingRequests).toEqual([]);
  });
});

// §14: "a large share of customers will design on a phone", and a class representative filling in
// sixty names is as likely to be on one as anybody. The table has to be operable at 393 px — which
// in practice means the *page* must not scroll sideways, however wide the table itself gets.
test("@mobile the class table is usable on a phone", async ({ page }) => {
  const setId = await openClassList(page);

  const stored = waitForApiJson<RowsResponse>(page, "PUT", `/personalization-sets/${setId}/rows`);
  await pasteColumn(page, [NAME_POOL[0], NAME_POOL[1]]);
  await page.getByRole("button", { name: t(LOCALE, "Personalization.save") }).click();
  const rows = await stored;

  expect(rows.row_count).toBe(2);
  expect(rows.flagged_count).toBe(0);
  await expect(page.getByRole("textbox")).toHaveCount(2);

  // The table scrolls inside its own box; the document does not. A page that scrolls horizontally
  // on a phone is a page where the save button is off-screen while you are typing in the last
  // column, which is the failure this assertion exists to catch.
  const overflows = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(overflows).toBe(false);
});
