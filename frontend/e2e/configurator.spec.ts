import { expect, test } from "@playwright/test";

import { canvasTexts, getApiJson, waitForApiJson, type SavedDesign } from "./fixtures/api";
import { t } from "./fixtures/messages";

// The §15 Phase-3 acceptance, driven in a browser: pick a stole, type Arabic on the canvas, watch
// the server quote arrive, save, resume from the saved id, add to cart, see the line in the cart.
//
// Run in **`ar`**, the default locale: this is an Arabic-first product, so the primary locale is the
// one the happy path has to hold in, and the text typed below is shaped and laid out RTL on a
// canvas that itself does not mirror (§12).
//
// **Nothing here names a stole, a colour or a print method.** Rule 4 puts those in database rows, so
// the spec picks the first style and the first colour the API offers and reads back whichever method
// the rule engine allowed. That is also the honest test of §15's "adding a new stole colour to the
// database changes the UI with no code deployment" — a spec that clicked a named swatch would have
// to be edited when the shop edits its inventory, which is precisely the coupling the rule forbids.

const LOCALE = "ar";

// A distinctive Arabic phrase: joined script, so a shaping regression shows as a wrong render, and
// distinctive enough that finding it in the saved canvas proves it was typed rather than defaulted.
const GRADUATE_TEXT = "دفعة النور";

// The section anchors the configurator's tools already carry for accessibility. Addressing panels
// by `aria-labelledby` rather than by their heading text keeps a spec stable across a re-wording
// and keeps the copy in the message files where it belongs.
const STYLE_PANEL = 'section[aria-labelledby="style-picker-heading"]';
const COLOUR_PANEL = 'section[aria-labelledby="stole-picker-heading"]';
const METHOD_PANEL = 'section[aria-labelledby="method-heading"]';
const VINYL_PANEL = 'section[aria-labelledby="vinyl-heading"]';
const SUBLIMATION_PANEL = 'section[aria-labelledby="sublimation-heading"]';
const TEXT_PANEL = 'section[aria-labelledby="text-tool-heading"]';
const PRICE_PANEL = 'section[aria-labelledby="price-heading"]';
const ACTIONS_PANEL = 'section[aria-labelledby="design-actions-heading"]';

test("a guest designs an Arabic stole, saves it, resumes it and adds it to the cart", async ({
  page,
}) => {
  await test.step("the configurator opens RTL and offers the catalogue", async () => {
    await page.goto(`/${LOCALE}/configure`);
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(page.locator(`${STYLE_PANEL} button`).first()).toBeVisible();
  });

  await test.step("picking a style and a colour resolves a stole and mounts the canvas", async () => {
    await page.locator(`${STYLE_PANEL} button`).first().click();
    // The first colour the chosen cut is actually offered in. A colour the cut has no matrix cell
    // for renders disabled rather than hidden (§5.1), so `:not([disabled])` is the availability
    // rule as the UI states it.
    await page.locator(`${COLOUR_PANEL} button:not([disabled])`).first().click();
    await expect(page.locator("canvas[aria-label]")).toBeVisible();
  });

  await test.step("the rule engine selects an allowed print method with no click", async () => {
    // §5.1: `allowed_methods` is a property of the fabric. Whichever methods this stole permits,
    // exactly one must end up pressed — the customer never faces a configurator with no method.
    await expect(page.locator(`${METHOD_PANEL} button[aria-pressed="true"]`)).toHaveCount(1);
  });

  await test.step("a printable colour is chosen before anything is drawn", async () => {
    // Which colour tool is on screen follows from the method the rule engine just settled, so the
    // spec waits for whichever one appeared instead of naming a method (Rule 4): vinyl offers the
    // shop's stocked swatches — each one a press pass — while sublimation offers a free hex picker
    // because it can print any colour. On sublimation the picker's own default is already
    // printable; on vinyl nothing is until a stocked colour is picked, which is why a customer
    // picks the colour before drawing and why the server refuses a design that did not.
    const swatch = page.locator(`${VINYL_PANEL} button:not([disabled])`).first();
    const hexPicker = page.locator(`${SUBLIMATION_PANEL} input[type="color"]`);
    await expect(swatch.or(hexPicker).first()).toBeVisible();
    if (await swatch.isVisible()) await swatch.click();
  });

  await test.step("typing Arabic on the canvas re-quotes the design", async () => {
    await page
      .locator(TEXT_PANEL)
      .getByRole("button", { name: t(LOCALE, "Configurator.textTool.addText") })
      .click();

    // The new box is created selected and already in edit mode with its placeholder selected, so
    // the size control appearing is the signal that the canvas is ready to take keystrokes.
    await expect(
      page.locator(TEXT_PANEL).getByLabel(t(LOCALE, "Configurator.textTool.size")),
    ).toBeVisible();

    // The canvas → store sync is debounced (§5.3 / Rule 6), and the quote is keyed on the revision
    // it bumps — so the re-quote request *is* the "the edit reached the store" signal. Waiting on it
    // beats sleeping through the debounce. Any response counts, including a refusal: whether the
    // design was priceable is the next step's assertion, and it says so in the server's own words
    // instead of failing here as a bare timeout.
    const quoted = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/pricing/quote" &&
        response.request().method() === "POST",
    );
    await page.keyboard.type(GRADUATE_TEXT, { delay: 20 });
    await page.keyboard.press("Escape");
    await quoted;
  });

  await test.step("the price panel shows the server's quote", async () => {
    // Rule 2: the assertion is that a server-computed figure is *displayed*, never that a particular
    // number is right — the pricing arithmetic is pytest's job, and there is no formula here to check.
    const price = page.locator(PRICE_PANEL);
    await expect(price.getByText(t(LOCALE, "Configurator.pricePanel.loading"))).toHaveCount(0);
    await expect(price.getByText(t(LOCALE, "Configurator.pricePanel.total"))).toBeVisible();
    await expect(price.getByRole("alert")).toHaveCount(0);
  });

  const saved = await test.step(
    "saving stores the Arabic text server-side",
    async (): Promise<SavedDesign> => {
      const created = waitForApiJson<SavedDesign>(page, "POST", "/designs");
      await page
        .locator(ACTIONS_PANEL)
        .getByRole("button", { name: t(LOCALE, "Configurator.actions.save") })
        .click();
      const design = await created;

      await expect(page.getByText(t(LOCALE, "Configurator.actions.saved"))).toBeVisible();
      // What the server stored, not what the canvas is drawing.
      expect(canvasTexts(design.canvas_json)).toContain(GRADUATE_TEXT);
      return design;
    },
  );

  await test.step("resuming by id restores the design", async () => {
    await page.goto(`/${LOCALE}/configure?design=${saved.id}`);
    await expect(page.locator("canvas[aria-label]")).toBeVisible();
    await expect(page.locator(`${METHOD_PANEL} button[aria-pressed="true"]`)).toHaveCount(1);
    await expect(page.locator(PRICE_PANEL).getByText(t(LOCALE, "Configurator.pricePanel.total"))).toBeVisible();

    // Read the design back on this session's own cookies: resume is owner-scoped (§5.3), so a
    // design this session could not see would 404 rather than load.
    const resumed = await getApiJson<SavedDesign>(page, `/designs/${saved.id}`);
    expect(canvasTexts(resumed.canvas_json)).toContain(GRADUATE_TEXT);
  });

  await test.step("the resumed design goes into the cart", async () => {
    await page
      .locator(ACTIONS_PANEL)
      .getByRole("button", { name: t(LOCALE, "Configurator.actions.addToCart") })
      .click();
    await expect(page.getByText(t(LOCALE, "Configurator.actions.added"))).toBeVisible();
    await expect(page.locator(ACTIONS_PANEL).getByRole("alert")).toHaveCount(0);
  });

  await test.step("the cart page lists the configured stole", async () => {
    await page.goto(`/${LOCALE}/cart`);
    // A design line carries no variant identity at all — every variant field on it is null. This is
    // the assertion the Phase-5 T15 fix in `lib/api/cart.ts` exists for: with the variant fields
    // required, the whole cart response fails to parse and this page renders one alert and nothing
    // else, for a customer whose item *was* in fact added.
    // Scoped to `main`: Next's route announcer is a permanent `role="alert"` outside it, so an
    // unscoped query never reaches zero on any page in this app.
    await expect(page.locator("main").getByRole("alert")).toHaveCount(0);
    await expect(page.getByText(t(LOCALE, "Cart.grandTotal"))).toBeVisible();
    // A configured stole's secondary identity is how it will be printed, not a SKU it does not have.
    await expect(
      page.getByText(t(LOCALE, `Configurator.method.${saved.method}`)),
    ).toBeVisible();
  });
});

// §14: "Mobile-first … a bottom sheet toolbar rather than a desktop side panel." Below `md` the
// ToolPanel is a different thing — a fixed sheet with a collapse handle — and nothing that runs at
// 1280 px ever touches it. This is the harness's mobile lane, live from T11 so T12–T14 can put
// their own 393 px specs in it (`grep`/`grepInvert` on the tag route each spec to one project).
test("@mobile the configurator opens as a collapsible bottom sheet on a phone", async ({ page }) => {
  await page.goto(`/${LOCALE}/configure`);

  const handle = page.getByRole("button", { name: t(LOCALE, "Configurator.toolPanel.title") });
  await expect(handle).toBeVisible();
  await expect(handle).toHaveAttribute("aria-expanded", "true");

  // The sheet opens expanded — before a stole is picked it *is* the page — and folds away to give
  // the canvas the screen.
  await handle.click();
  await expect(handle).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator(`${STYLE_PANEL} button`).first()).toBeHidden();

  await handle.click();
  await expect(handle).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator(`${STYLE_PANEL} button`).first()).toBeVisible();
});
