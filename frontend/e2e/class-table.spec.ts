import { expect, test, type Request } from "@playwright/test";

import { getApiJson, waitForApiJson } from "./fixtures/api";
import {
  FIELD_KEY,
  LOCALE,
  NAME_POOL,
  openClassList,
  pasteColumn,
} from "./fixtures/class-master";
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
type SetResponse = { id: string; row_count: number; master_design_id: string };

// A class list as a phone's spreadsheet app exports it: a header row naming the design's field,
// then one graduate per line. UTF-8 Arabic, because that is what the file will actually contain.
const IMPORT_NAMES = ["نور الدين قنة", "هدى بن حليم", "طارق الورفلي"];
const IMPORT_CSV = [FIELD_KEY, ...IMPORT_NAMES].join("\n");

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
    await expect(page.locator("table").getByRole("textbox")).toHaveCount(CLASS_SIZE);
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
    await expect(page.locator("table").getByRole("textbox")).toHaveCount(CLASS_SIZE);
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
    await expect(page.locator("table").getByRole("textbox")).toHaveCount(IMPORT_NAMES.length);
    // The blocking banner is gone with the empty rows that caused it.
    await expect(page.getByText(t(LOCALE, "Personalization.summary.blocked"))).toHaveCount(0);
  });

  await test.step("the class table never asks for a price", async () => {
    expect(pricingRequests).toEqual([]);
  });

  // Last on purpose: this step goes back to the **editor**, which quotes on every edit and is
  // supposed to, so it has to run after the assertion above has been made.
  await test.step("clicking through after a reload reopens the same roster", async () => {
    // Phase-7 T23. The set id lives in the configurator store, which a reload clears, and the
    // button used to go straight to `POST` — so the representative got an empty roster beside the
    // sixty names, with the class link their graduates hold still pointing at the first one.
    //
    // Reloading the class table proves nothing about that (the id is in its URL). The reload that
    // matters is the *editor's*, resumed the way a customer returns to a saved design.
    const { master_design_id } = await getApiJson<SetResponse>(
      page,
      `/personalization-sets/${setId}`,
    );

    const lookups: string[] = [];
    const collect = (request: Request) => {
      if (new URL(request.url()).pathname === "/personalization-sets") {
        lookups.push(request.method());
      }
    };
    await page.goto(`/${LOCALE}/configure?design=${master_design_id}`);
    page.on("request", collect);

    // The button's own presence is the assertion that the resume landed: it exists only once the
    // canvas has pushed a marked field into the store.
    const classList = page.getByRole("button", {
      name: t(LOCALE, "Configurator.actions.classList"),
    });
    await expect(classList).toBeVisible();
    await classList.click();

    // The same roster — the one holding the names — and it was **resolved, not created**.
    await expect(page).toHaveURL(new RegExp(`/${LOCALE}/configure/class/${setId}$`));
    await expect(
      page.getByText(
        t(LOCALE, "Personalization.summary.rows", { count: String(IMPORT_NAMES.length) }),
      ),
    ).toBeVisible();
    page.off("request", collect);
    expect(lookups).toEqual(["GET"]);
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
  await expect(page.locator("table").getByRole("textbox")).toHaveCount(2);

  // The table scrolls inside its own box; the document does not. A page that scrolls horizontally
  // on a phone is a page where the save button is off-screen while you are typing in the last
  // column, which is the failure this assertion exists to catch.
  const overflows = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(overflows).toBe(false);
});
