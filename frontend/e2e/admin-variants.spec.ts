import { expect, test, type Locator, type Page } from "@playwright/test";

import { signInAsAdmin } from "./fixtures/admin";
import { getApiJson } from "./fixtures/api";
import { t } from "./fixtures/messages";

// **§11's "catalogue CRUD", walked for the part of it that had no screen** (phase-7 T16).
//
// The Phase-1 T6 API could create, edit and delete product variants from 2026-08-14; nothing in
// the dashboard called it, and the deferral note said only "a later task can add the editor", so
// for five phases a SKU, a size or a stock count could be changed only with an HTTP client or by
// re-running the seed. The T16 verify clause is one sentence:
//
// > a variant is created, edited and stock-adjusted through the dashboard and appears on the
// > storefront product page.
//
// This spec is that sentence, plus the two things worth asserting that it does not say:
//
//  1. **the attribute's JSON type survives a round trip.** `attributes` is free-form JSONB holding
//     both bilingual labels (strings) and printed dimensions (numbers), and the numbers are
//     load-bearing — `preflight/findings.variantOrderedSize` answers `null` for a width that comes
//     back as `"210"`, so §9's DPI check falls to `not_checked` and nothing reports an error. A
//     screen that stringified everything would break that the first time someone fixed a typo, and
//     no assertion about rendered text could see it. So the type is read back off the API.
//  2. **a duplicate SKU is refused in words.** `admin.variant_sku_taken` has existed since T6 with
//     no wording in either locale, which means it reached the screen as "something went wrong".
//
// Run in `ar`, the default locale, with `dir="rtl"` asserted (Rule 5).
//
// **What this spec may not do.** Rule 4 — it names no seeded product, SKU, colour or size: it takes
// whichever active product the catalogue offers first and invents everything it types. Rule 2 — it
// types a price difference and never asserts a price; the availability band it checks is read off
// the public API rather than derived from the stock it entered, because the threshold that bands it
// is a `Setting` row and a spec that hardcoded one would be asserting on this shop's configuration.

const LOCALE = "ar";

// Invented, never seeded — the spec creates the row it later looks for, which is what lets it name
// one at all (Rule 4). `make test-e2e` reseeds `nibras_scratch` first, so it is free every run.
const VARIANT = {
  sku: "E2E-OPTION-1",
  // **Negative on purpose.** `price_delta` is the one money field whose contract is signed
  // (`schemas/admin_catalogue`: "signed minor units") — an option may cost less than the product's
  // base price — and the unsigned parser every other price field uses answers `NaN` for a minus,
  // which `JSON.stringify` writes as `null` and the API answers 422 to. The magnitude is typed and
  // never asserted (Rule 2); only the **sign** is, which is a fact about the contract rather than
  // about a price.
  priceDeltaLyd: "-1",
  stock: 7,
  // Two attributes of the two types that matter, with keys that belong to no product in the
  // catalogue: this spec is about the mechanism, not about anything the shop sells.
  labelKey: "e2e_label_en",
  labelValue: "E2E option",
  measureKey: "e2e_width_mm",
  measureValue: "210",
} as const;

/** The admin list rows this spec reads. Not a mirror of the schema — only what it needs. */
type AdminProductListItem = { id: number; slug: string; is_active: boolean };
/** The admin detail, ditto. `attributes` stays `unknown`-valued: its types are the assertion. */
type AdminProductDetail = {
  variants: {
    id: number;
    sku: string;
    stock_qty: number;
    price_delta: number;
    attributes: Record<string, unknown>;
  }[];
};
/** The public detail, for the band the storefront draws and this spec must not re-derive. */
type PublicProduct = { variants: { sku: string; availability: string }[] };

/**
 * The variant form that is currently open, located by its own heading.
 *
 * Scoped rather than addressed page-wide because the product editor above it has a "Type" select of
 * its own (`Admin.typeLabel`), and an attribute row has one too — two different questions that
 * happen to share a noun. Filtering the `<form>` by the heading inside it is also what
 * distinguishes the create form from the "new option" button, which carries the same words.
 */
function openForm(page: Page, mode: "createVariant" | "editVariant"): Locator {
  return page
    .locator("form")
    .filter({ has: page.getByRole("heading", { name: t(LOCALE, `Admin.${mode}`) }) });
}

/** Add one attribute row and fill it. Rows are addressed by position, which is how they are keyed. */
async function addAttribute(
  form: Locator,
  index: number,
  key: string,
  kind: "text" | "number",
  value: string,
) {
  await form.getByRole("button", { name: t(LOCALE, "Admin.addAttribute") }).click();
  await form.getByLabel(t(LOCALE, "Admin.attributeKey")).nth(index).fill(key);
  await form.getByLabel(t(LOCALE, "Admin.attributeType")).nth(index).selectOption(kind);
  await form.getByLabel(t(LOCALE, "Admin.attributeValue")).nth(index).fill(value);
}

test("an option is created, corrected, stock-adjusted, seen in the shop and removed", async ({
  page,
}) => {
  await signInAsAdmin(page, LOCALE);

  // Whichever product the shop has on sale, not a named one (Rule 4). A catalogue with nothing
  // active has no product page to look at, which is a legitimate state and not a failure here.
  const products = await getApiJson<AdminProductListItem[]>(page, "/admin/products");
  const product = products.find((row) => row.is_active);
  test.skip(product === undefined, "no active product to hang an option on");
  if (product === undefined) return;

  const editorUrl = `/${LOCALE}/admin/products/${product.id}`;
  const detail = () => getApiJson<AdminProductDetail>(page, `/admin/products/${product.id}`);
  const saved = async () => (await detail()).variants.find((v) => v.sku === VARIANT.sku);

  await test.step("the shop adds an option, with a label and a measurement", async () => {
    await page.goto(editorUrl);
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "Admin.variantsTitle") }),
    ).toBeVisible();

    await page.getByRole("button", { name: t(LOCALE, "Admin.newVariant") }).click();
    const form = openForm(page, "createVariant");
    await form.getByLabel(t(LOCALE, "Admin.sku")).fill(VARIANT.sku);
    await form.getByLabel(t(LOCALE, "Admin.priceDelta")).fill(VARIANT.priceDeltaLyd);
    await form.getByLabel(t(LOCALE, "Admin.stockQty")).fill(String(VARIANT.stock));
    await addAttribute(form, 0, VARIANT.labelKey, "text", VARIANT.labelValue);
    await addAttribute(form, 1, VARIANT.measureKey, "number", VARIANT.measureValue);
    await form.getByRole("button", { name: t(LOCALE, "Admin.addVariant") }).click();

    await expect(page.getByRole("cell", { name: VARIANT.sku })).toBeVisible();
  });

  await test.step("the measurement is stored as a number, not as text", async () => {
    const variant = await saved();
    expect(variant, "the new option is not on the product").toBeDefined();
    expect(variant?.stock_qty).toBe(VARIANT.stock);
    expect(variant?.price_delta).toBeLessThan(0);
    // The label is a string and the measurement is a number — the distinction the type selector
    // exists for, and the one §9's DPI check reads (D12). Asserted on `typeof`, because both
    // render identically on the screen.
    expect(variant?.attributes[VARIANT.labelKey]).toBe(VARIANT.labelValue);
    expect(typeof variant?.attributes[VARIANT.measureKey]).toBe("number");
    expect(variant?.attributes[VARIANT.measureKey]).toBe(Number(VARIANT.measureValue));
  });

  await test.step("the same code twice is refused in words, not as a shrug", async () => {
    await page.getByRole("button", { name: t(LOCALE, "Admin.newVariant") }).click();
    const form = openForm(page, "createVariant");
    await form.getByLabel(t(LOCALE, "Admin.sku")).fill(VARIANT.sku);
    await form.getByLabel(t(LOCALE, "Admin.priceDelta")).fill(VARIANT.priceDeltaLyd);
    await form.getByLabel(t(LOCALE, "Admin.stockQty")).fill(String(VARIANT.stock));
    await form.getByRole("button", { name: t(LOCALE, "Admin.addVariant") }).click();

    // The `admin.variant_sku_taken` wording, added with this screen — not `Admin.errors.generic`.
    await expect(
      form.getByText(t(LOCALE, "Admin.errors.admin_variant_sku_taken")),
    ).toBeVisible();
    await form.getByRole("button", { name: t(LOCALE, "Admin.cancel") }).click();
  });

  await test.step("the option reaches the storefront", async () => {
    // The band comes off the public API rather than from the stock this spec typed: `availability`
    // is derived server-side against a `Setting` threshold, so which band 7 units falls in is this
    // shop's configuration, not this spec's business (Rule 4). What is asserted is that the option
    // is offered at all, and that the page says whatever the API says.
    const before = await getApiJson<PublicProduct>(
      page,
      `/catalogue/products/${product.slug}?locale=${LOCALE}`,
    );
    const offered = before.variants.find((v) => v.sku === VARIANT.sku);
    expect(offered, "the new option is not in the public catalogue").toBeDefined();
    expect(offered?.availability).not.toBe("out_of_stock");

    await page.goto(`/${LOCALE}/product/${product.slug}`);
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    const row = page.getByText(VARIANT.sku).first();
    await expect(row).toBeVisible();
    await expect(
      page.getByText(t(LOCALE, `Product.availability.${offered?.availability}`)).first(),
    ).toBeVisible();
  });

  await test.step("stock is adjusted to nothing, and the shop stops offering it", async () => {
    await page.goto(editorUrl);
    await page
      .getByRole("row", { name: new RegExp(VARIANT.sku) })
      .getByRole("button", { name: t(LOCALE, "Admin.edit") })
      .click();
    const form = openForm(page, "editVariant");
    // The form opens on the stored row, so the attributes are already there — which is the round
    // trip the number lane has to survive; the assertion on it comes after the save.
    await expect(form.getByLabel(t(LOCALE, "Admin.attributeValue")).nth(1)).toHaveValue(
      VARIANT.measureValue,
    );
    await form.getByLabel(t(LOCALE, "Admin.stockQty")).fill("0");
    await form.getByRole("button", { name: t(LOCALE, "Admin.saveVariant") }).click();

    // The form closes only once the save has returned *and* the product query has been refetched
    // (`onSuccess` awaits the invalidation before `onDone`), so its disappearance is the signal
    // that the row on screen is the row on the server. Reading the API before that raced the PATCH
    // and read back the old count.
    await expect(form).toHaveCount(0);
    await expect(
      page
        .getByRole("row", { name: new RegExp(VARIANT.sku) })
        // `exact`, because an accessible name matches on substring by default and every other cell
        // in this row happens to contain a zero — the price difference and the measurement both do.
        .getByRole("cell", { name: "0", exact: true }),
    ).toBeVisible();

    const variant = await saved();
    expect(variant?.stock_qty).toBe(0);
    // Editing one field did not rewrite the others: the measurement is still a number.
    expect(typeof variant?.attributes[VARIANT.measureKey]).toBe("number");

    const after = await getApiJson<PublicProduct>(
      page,
      `/catalogue/products/${product.slug}?locale=${LOCALE}`,
    );
    // Zero is zero whatever the threshold is, so this band is safe to name (Rule 4).
    expect(after.variants.find((v) => v.sku === VARIANT.sku)?.availability).toBe("out_of_stock");
  });

  await test.step("removing it asks first, then removes it everywhere", async () => {
    const row = page.getByRole("row", { name: new RegExp(VARIANT.sku) });
    await row.getByRole("button", { name: t(LOCALE, "Admin.deleteVariant") }).click();
    // Irreversible, and it takes any cart line holding it with it, so the row asks before acting.
    await expect(row.getByText(t(LOCALE, "Admin.confirmDeleteVariant"))).toBeVisible();
    await row.getByRole("button", { name: t(LOCALE, "Admin.confirmDelete") }).click();

    await expect(page.getByRole("cell", { name: VARIANT.sku })).toHaveCount(0);
    expect(await saved()).toBeUndefined();

    const gone = await getApiJson<PublicProduct>(
      page,
      `/catalogue/products/${product.slug}?locale=${LOCALE}`,
    );
    expect(gone.variants.some((v) => v.sku === VARIANT.sku)).toBe(false);
  });
});
