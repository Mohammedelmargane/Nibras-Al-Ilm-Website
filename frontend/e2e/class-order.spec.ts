import { expect, test } from "@playwright/test";

import { getApiJson, waitForApiJson, type PlacedOrder } from "./fixtures/api";
import { GUEST } from "./fixtures/checkout-data";
import { FIELD_KEY, LOCALE, NAME_POOL, openClassList, pasteColumn } from "./fixtures/class-master";
import { t, tPrefix } from "./fixtures/messages";

// **The §15 Phase-6 acceptance, in a browser** (Phase-6 T16):
//
// > a class representative uploads 60 names, sees warnings for three that overflow the field,
// > corrects them, checks out as one order, and the production ZIP contains 60 correctly named
// > subfolders plus a master index.
//
// The first four clauses are here. The fifth is not, and the reason is a deliberate part of the
// design rather than a gap: generating production files needs the §8 proof approved, and the proof
// token is **never exposed on an admin response** (`schemas/admin_order.py` — "staff can read it
// here, never write it"; the customer's token is its only source). A browser has no way to reach
// it without a database handle, so the ZIP is asserted where it can be: at sixty in the T16 live
// run, and in `backend/tests/test_admin_production_api.py`, which re-opens the archive and reads
// the `{index}_{name}` members and the master index out of it.
//
// This spec exists because T15 recorded the opposite mistake — an acceptance proven once, by hand,
// and then not repeatable. Run in `ar`, the default locale: the payload is Arabic names in an RTL
// table, which is the only way this flow is ever really used.

const CLASS_SIZE = 60;

// **Three names measured to overflow the seeded field, and measured is the operative word.**
//
// The class-table fixture deliberately uses blank cells for its flagged rows, and says why: an
// empty cell is a verdict the server reaches from the row alone, while an overflow is a verdict
// about harfbuzz advances against a particular platen. §15's "three that overflow" is the second
// kind, so it belongs here, against the real thing.
//
// Measured through the server's own `services/personalization_rows`, against the master
// `openClassList` draws on the seeded stole — Amiri at 50 mm, turned 90°, at the editor's default
// placement 40% down a 250 × 1600 mm side strip:
//
//     room the field's run has ......................................  960.00 mm
//     the ten names in NAME_POOL ...................................  201-347 mm   21-30% of it
//     "عبد الرحمن محمد المبروك الفيتوري الترهوني الزوي بن سعيد المصراتي الشريف"       1215.60 mm   127%
//     "محمد عبد الرحمن بن إبراهيم القذافي الورفلي المصراتي الفيتوري الزوي بن سعيد"     1216.45 mm   127%
//     "فاطمة الزهراء بنت عبد السلام المصراتي الشريف الورفلي القذافي الترهوني بن عيسى"  1318.75 mm   137%
//
// **They are long because the seeded stole is 1.6 m and the default lettering is 50 mm**, which is
// worth saying plainly: on this platen at this size almost nothing a person is actually called
// overflows. These are full formal name chains — given name, father, grandfather, tribe — the kind
// of string that arrives when someone pastes an identity-card name into a class list, and the kind
// §7 item 3 exists to catch before sixty stoles are pressed.
//
// The ~27% margin is why these three and not the shortest strings that happened to overflow: a
// name sitting at 100.6% of the room is one font revision away from silently becoming a passing
// row, and this spec would then still be green while testing nothing.
const OVERFLOWING = [
  "عبد الرحمن محمد المبروك الفيتوري الترهوني الزوي بن سعيد المصراتي الشريف",
  "محمد عبد الرحمن بن إبراهيم القذافي الورفلي المصراتي الفيتوري الزوي بن سعيد",
  "فاطمة الزهراء بنت عبد السلام المصراتي الشريف الورفلي القذافي الترهوني بن عيسى",
];

// What the representative shortens them to — the correction §15 asks for, and the form it takes in
// a real shop: the graduate is asked which part of their name goes on the stole.
const CORRECTED = ["عبد الرحمن الفيتوري", "محمد بن إبراهيم الورفلي", "فاطمة الزهراء الشريف"];

// Where the three sit in the class list. Interior and spread out, so a table that flagged its rows
// by position rather than by verdict could not accidentally agree with the server.
const OVERFLOW_ROWS = [7, 28, 51];

/** What the rows endpoint answers. Only the fields this spec reads back. */
type RowsResponse = {
  set_id: string;
  row_count: number;
  flagged_count: number;
  blocks_checkout: boolean;
  rows: {
    row_index: number;
    values: Record<string, string>;
    status: string;
    issues: { code: string; severity: string }[];
    fitted_sizes: Record<string, number>;
    fitted_widths: Record<string, number>;
  }[];
};

/** Sixty graduates: fifty-seven ordinary names and the three that will not fit. */
function classList(): string[] {
  const names = Array.from(
    { length: CLASS_SIZE },
    (_, index) => NAME_POOL[index % NAME_POOL.length],
  );
  OVERFLOW_ROWS.forEach((row, which) => {
    names[row] = OVERFLOWING[which];
  });
  return names;
}

test("a class representative orders sixty stoles, three of which do not fit at first", async ({
  page,
}) => {
  const setId = await test.step("a marked master opens an empty class list", async () => {
    const id = await openClassList(page);
    await expect(page.getByRole("columnheader", { name: FIELD_KEY })).toBeVisible();
    return id;
  });

  const stored =
    await test.step("sixty names go in, and exactly three come back flagged", async (): Promise<RowsResponse> => {
      await pasteColumn(page, classList());
      await expect(page.locator("table").getByRole("textbox")).toHaveCount(CLASS_SIZE);

      const saved = waitForApiJson<RowsResponse>(
        page,
        "PUT",
        `/personalization-sets/${setId}/rows`,
      );
      await page.getByRole("button", { name: t(LOCALE, "Personalization.save") }).click();
      const rows = await saved;

      // §15's own numbers, asserted against the server's bytes first.
      expect(rows.row_count).toBe(CLASS_SIZE);
      expect(rows.flagged_count).toBe(OVERFLOWING.length);

      // **And flagged for the right reason, on the right rows.** A count alone would pass if the
      // three flags were three empty cells; this pins the verdict to the overflow code and to the
      // rows the long names went into.
      const flagged = rows.rows.filter((row) => row.status !== "ok");
      expect(flagged.map((row) => row.row_index)).toEqual(OVERFLOW_ROWS);
      for (const row of flagged) {
        expect(row.issues.map((issue) => issue.code)).toEqual(["personalization.row_text_shrunk"]);
        // Q10's auto-shrink: the server solved a smaller size for the field, and T16's box re-fit
        // solved the width to go with it. Both are the numbers the preview and the press use.
        expect(Object.keys(row.fitted_sizes)).toHaveLength(1);
        expect(Object.keys(row.fitted_widths)).toHaveLength(1);
      }

      // The seeded shop ships `configurator.min_text_height_mm` at 0 — what is too small to press
      // is measured on the shop's own press, so Rule 4 keeps the number out of the code and the
      // seed leaves the hard tier off. An overflow is therefore Q9's *first* tier here: a warning
      // the representative may accept, not a block. The T16 live run exercises the second tier by
      // setting that row; a browser spec must not, because `make test-e2e` reseeds.
      expect(rows.blocks_checkout).toBe(false);

      return rows;
    });

  await test.step("the page shows the server's counts and the server's reason", async () => {
    await expect(
      page.getByText(t(LOCALE, "Personalization.summary.rows", { count: String(CLASS_SIZE) })),
    ).toBeVisible();
    await expect(
      page.getByText(
        t(LOCALE, "Personalization.summary.flagged", { count: String(OVERFLOWING.length) }),
      ),
    ).toBeVisible();

    // The wording is the message for `personalization.row_text_shrunk` — "it will be pressed
    // smaller, at N mm, to fit" — carrying a millimetre figure this page did not compute. Matched
    // on the placeholder-free head of the sentence, since the number is the server's.
    await expect(
      page.getByText(t(LOCALE, "Personalization.rowIssues.severityWarning")),
    ).toHaveCount(OVERFLOWING.length);
    await expect(
      page
        .getByText(tPrefix(LOCALE, "Personalization.rowIssues.personalization_row_text_shrunk"))
        .first(),
    ).toBeVisible();
  });

  await test.step("the representative corrects the three and nothing is flagged", async () => {
    for (const [which, row] of OVERFLOW_ROWS.entries()) {
      // The cell label carries the **displayed** row number, which is 1-based and rendered in the
      // locale's numerals by the page — but its accessible name is built from the same message with
      // a Western number, exactly as the class-table spec addresses it.
      await page
        .getByLabel(
          t(LOCALE, "Personalization.cellLabel", { field: FIELD_KEY, row: String(row + 1) }),
        )
        .fill(CORRECTED[which]);
    }

    const saved = waitForApiJson<RowsResponse>(page, "PUT", `/personalization-sets/${setId}/rows`);
    await page.getByRole("button", { name: t(LOCALE, "Personalization.save") }).click();
    const rows = await saved;

    expect(rows.row_count).toBe(CLASS_SIZE);
    expect(rows.flagged_count).toBe(0);
    expect(rows.rows.every((row) => row.status === "ok")).toBe(true);
    // The set is still the same roster, corrected — not a new one beside the old.
    expect(rows.set_id).toBe(stored.set_id);

    await expect(
      page.getByText(t(LOCALE, "Personalization.summary.flagged", { count: "0" })),
    ).toBeVisible();
  });

  await test.step("sixty names make one cart line whose quantity cannot be edited", async () => {
    await page
      .getByRole("button", {
        name: t(LOCALE, "Personalization.order.add", { count: String(CLASS_SIZE) }),
      })
      .click();

    await expect(page).toHaveURL(new RegExp(`/${LOCALE}/cart$`));
    // §7 item 5: **one** line for the whole class, sixty names on it…
    await expect(
      page.getByText(t(LOCALE, "Cart.names", { count: String(CLASS_SIZE) })),
    ).toBeVisible();
    // …and phase-6 Q5: the quantity is the row count, so there is no stepper to disagree with it.
    await expect(page.locator("main").getByRole("spinbutton")).toHaveCount(0);
  });

  await test.step("the class checks out as one order", async () => {
    await page.getByRole("link", { name: t(LOCALE, "Cart.checkout") }).click();
    await page.getByLabel(t(LOCALE, "Checkout.fields.customerName")).fill(GUEST.customerName);
    await page.getByLabel(t(LOCALE, "Checkout.fields.customerPhone")).fill(GUEST.customerPhone);
    await page.getByLabel(t(LOCALE, "Checkout.fields.customerEmail")).fill(GUEST.customerEmail);
    await page.getByRole("radio", { name: t(LOCALE, "Checkout.fulfilment.delivery") }).check();
    await page.getByLabel(t(LOCALE, "Checkout.fields.recipientName")).fill(GUEST.recipientName);
    await page.getByLabel(t(LOCALE, "Checkout.fields.recipientPhone")).fill(GUEST.recipientPhone);
    await page.getByLabel(t(LOCALE, "Checkout.fields.line1")).fill(GUEST.line1);
    await page.getByLabel(t(LOCALE, "Checkout.fields.city")).fill(GUEST.city);
    await page.getByLabel(t(LOCALE, "Checkout.fields.region")).fill(GUEST.region);
    await page.getByRole("button", { name: t(LOCALE, "Checkout.getShippingOptions") }).click();

    const rates = page.locator('input[name="shipping-rate"]');
    await expect(rates.first()).toBeVisible();
    await rates.last().check();

    const placed = waitForApiJson<PlacedOrder>(page, "POST", "/checkout");
    await page.getByRole("button", { name: t(LOCALE, "Checkout.placeOrder") }).click();
    const order = await placed;

    await expect(
      page.getByRole("heading", { name: t(LOCALE, "Checkout.success.title") }),
    ).toBeVisible();
    // **One** order number for sixty stoles — the clause §15 states and the reason the whole
    // Phase-6 cart line exists.
    expect(order.order_number).toMatch(/^NB-\d{4}-\d{4}$/);
    await expect(page.getByText(order.order_number)).toBeVisible();
  });

  await test.step("the next class off the same master gets a roster of its own", async () => {
    // The other half of phase-7 T23, and the one a resume could plausibly have broken. Reopening
    // the editor now resolves a roster instead of creating one — and this roster has been **ordered**
    // (checkout closed it), so resolving onto it would trap the shop's repeat customer on sixty
    // names already pressed, with the table refusing every edit because a cart line was sold
    // against it. `entries_open` is the line between the two, so the second class starts clean.
    const frozen = await getApiJson<{ master_design_id: string; entries_open: boolean }>(
      page,
      `/personalization-sets/${setId}`,
    );
    expect(frozen.entries_open).toBe(false);

    await page.goto(`/${LOCALE}/configure?design=${frozen.master_design_id}`);
    const created = waitForApiJson<{ id: string }>(page, "POST", "/personalization-sets");
    await page
      .getByRole("button", { name: t(LOCALE, "Configurator.actions.classList") })
      .click();
    const second = await created;

    expect(second.id).not.toBe(setId);
    await expect(page).toHaveURL(new RegExp(`/${LOCALE}/configure/class/${second.id}$`));
    await expect(
      page.getByText(t(LOCALE, "Personalization.summary.rows", { count: "0" })),
    ).toBeVisible();
  });
});
