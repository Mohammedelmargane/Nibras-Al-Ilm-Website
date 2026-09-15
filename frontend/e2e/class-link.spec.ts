import { expect, test, type Page } from "@playwright/test";

import { waitForApiJson, type PlacedOrder } from "./fixtures/api";
import { GUEST, WRONG_PHONE } from "./fixtures/checkout-data";
import { FIELD_KEY, LOCALE, NAME_POOL, openClassList, pasteColumn } from "./fixtures/class-master";
import { t } from "./fixtures/messages";

// §7's two supporting features in a browser (Phase-6 T14): the **shareable class link** a
// classmate opens to type their own name, and the **group order status page** the class order is
// tracked on afterwards. Run in `ar`, the default locale, because both pages carry Arabic names.
//
// The class link is opened in a **second browser context**, and that is the point of the spec
// rather than a detail of it: a graduate who receives a forwarded message has no session, no cookie
// and no account, and the only way to prove the page works for them is to be them. Anything the
// representative's session would have supplied — a cart, a CSRF token, ownership of the design — is
// absent by construction rather than by assertion.

/** The classmate's own name — never one of the representative's, so "only mine" is checkable. */
const CLASSMATE = "ليلى بن عاشور";

/** What the class link answers. Only the fields this spec reads back. */
type ClassEntryResponse = { values: Record<string, string>; status: string };

/** The share token out of the link the table offers, so the API path can be waited on. */
function tokenOf(url: string): string {
  return url.slice(url.lastIndexOf("/") + 1);
}

/** Fill in the class-link form and send it, returning what the server stored. */
async function submitName(page: Page, token: string, name: string): Promise<ClassEntryResponse> {
  await page.getByLabel(FIELD_KEY).fill(name);
  const stored = waitForApiJson<ClassEntryResponse>(page, "POST", `/class/${token}/entries`);
  await page.getByRole("button", { name: t(LOCALE, "ClassLink.submit") }).click();
  return stored;
}

test("a classmate adds their own name, and the class order tracks by number plus phone", async ({
  page,
  browser,
}) => {
  const names = [NAME_POOL[0], NAME_POOL[1]];

  await test.step("the representative fills the table and is offered a link to share", async () => {
    await openClassList(page);
    await pasteColumn(page, names);
    await page.getByRole("button", { name: t(LOCALE, "Personalization.save") }).click();
    await expect(page.locator("table").getByRole("textbox")).toHaveCount(names.length);
  });

  // By role, not by label: the share block's `<section aria-labelledby>` carries the same accessible
  // name as the input inside it, so `getByLabel` matches both.
  const linkUrl = await page
    .getByRole("textbox", { name: t(LOCALE, "Personalization.share.title") })
    .inputValue();
  const token = tokenOf(linkUrl);
  // The set's own token, on this browser's origin — a `/class/` address, never the editor's
  // `?design=` resume (phase-6 Q11: two tokens, two capabilities).
  expect(linkUrl).toContain(`/${LOCALE}/class/`);
  expect(token.length).toBeGreaterThan(16);

  // A second browser context: its own cookie jar, and nothing in it.
  const classmateContext = await browser.newContext();
  const classmatePage = await classmateContext.newPage();

  try {
    await test.step("the link opens with no session, no login and no shop navigation", async () => {
      await classmatePage.goto(linkUrl);
      await expect(
        classmatePage.getByRole("heading", { name: t(LOCALE, "ClassLink.title") }),
      ).toBeVisible();

      // §12: Arabic is the default locale and this page is laid out RTL like every other.
      await expect(classmatePage.locator("html")).toHaveAttribute("dir", "rtl");

      // **No shop navigation.** This route sits outside the `(shop)` route group, so the site
      // header is not rendered at all — asserted as the element's absence rather than as its
      // invisibility, because a hidden header is still a header in the HTML.
      await expect(classmatePage.locator("header")).toHaveCount(0);
      await expect(
        classmatePage.getByRole("link", { name: t(LOCALE, "Common.siteName") }),
      ).toHaveCount(0);
      await expect(
        classmatePage.getByRole("link", { name: t(LOCALE, "Common.cart") }),
      ).toHaveCount(0);

      // **No session.** Nothing on this page bootstraps one (§13.8 — the token is the whole
      // credential), and the honest way to say that in a browser is by comparison: the storefront
      // session is an **httpOnly** cookie (§13.7), so the representative's jar has one and the
      // classmate's has none. Identified by that flag rather than by name — the cookie's name is
      // server configuration, and the locale cookie `next-intl` writes is not httpOnly.
      //
      // Both jars are read unfiltered: `cookies(url)` scopes by domain and path, and the app and
      // the API are both on `localhost`, so a port cannot separate them.
      const sessionCookies = (await page.context().cookies()).filter((c) => c.httpOnly);
      expect(sessionCookies.length).toBeGreaterThan(0);
      expect((await classmateContext.cookies()).filter((c) => c.httpOnly)).toEqual([]);

      // The form is the master's own fields (Rule 4 — this spec typed the key into the editor).
      await expect(classmatePage.getByLabel(FIELD_KEY)).toBeVisible();
    });

    await test.step("the roster is not on the page", async () => {
      // phase-6 Q12, at the only boundary that matters: not "the table is not rendered" but "no
      // classmate's name is anywhere in what the server sent". A class list is personal data and
      // this link is freely forwardable.
      const html = await classmatePage.content();
      for (const name of names) {
        expect(html).not.toContain(name);
      }
    });

    await test.step("submitting returns that person's own row and verdict", async () => {
      const stored = await submitName(classmatePage, token, CLASSMATE);
      expect(stored.values[FIELD_KEY]).toBe(CLASSMATE);

      await expect(
        classmatePage.getByRole("heading", { name: t(LOCALE, "ClassLink.doneTitle") }),
      ).toBeVisible();
      // Their own name, as the server stored it — and still nobody else's.
      await expect(classmatePage.getByText(CLASSMATE)).toBeVisible();
      const html = await classmatePage.content();
      for (const name of names) {
        expect(html).not.toContain(name);
      }

      // One shot (phase-6 Q13): the form is replaced, not reset.
      await expect(
        classmatePage.getByRole("button", { name: t(LOCALE, "ClassLink.submit") }),
      ).toHaveCount(0);
    });
  } finally {
    await classmateContext.close();
  }

  await test.step("the representative's table has the new row", async () => {
    await page.reload();
    await expect(page.locator("table").getByRole("textbox")).toHaveCount(names.length + 1);
    await expect(
      page.getByText(
        t(LOCALE, "Personalization.summary.rows", { count: String(names.length + 1) }),
      ),
    ).toBeVisible();
  });

  await test.step("ordering the list makes one cart line whose quantity cannot be edited", async () => {
    await page
      .getByRole("button", {
        name: t(LOCALE, "Personalization.order.add", { count: String(names.length + 1) }),
      })
      .click();

    await expect(page).toHaveURL(new RegExp(`/${LOCALE}/cart$`));
    // §7 item 5: **one** line for the whole class…
    await expect(page.getByText(t(LOCALE, "Cart.grandTotal"))).toBeVisible();
    await expect(
      page.getByText(t(LOCALE, "Cart.names", { count: String(names.length + 1) })),
    ).toBeVisible();
    // …and phase-6 Q5: no stepper on it. A number input is a `spinbutton`, so this is the absence
    // of the control itself rather than of a label.
    await expect(page.locator("main").getByRole("spinbutton")).toHaveCount(0);
  });

  const order = await test.step(
    "the class order is placed as one order",
    async (): Promise<PlacedOrder> => {
      await page.getByRole("link", { name: t(LOCALE, "Cart.checkout") }).click();
      await page.getByLabel(t(LOCALE, "Checkout.fields.customerName")).fill(GUEST.customerName);
      await page.getByLabel(t(LOCALE, "Checkout.fields.customerPhone")).fill(GUEST.customerPhone);
      await page.getByLabel(t(LOCALE, "Checkout.fields.customerEmail")).fill(GUEST.customerEmail);
      await page
        .getByRole("radio", { name: t(LOCALE, "Checkout.fulfilment.delivery") })
        .check();
      await page.getByLabel(t(LOCALE, "Checkout.fields.recipientName")).fill(GUEST.recipientName);
      await page.getByLabel(t(LOCALE, "Checkout.fields.recipientPhone")).fill(GUEST.recipientPhone);
      await page.getByLabel(t(LOCALE, "Checkout.fields.line1")).fill(GUEST.line1);
      await page.getByLabel(t(LOCALE, "Checkout.fields.city")).fill(GUEST.city);
      await page.getByLabel(t(LOCALE, "Checkout.fields.region")).fill(GUEST.region);
      await page
        .getByRole("button", { name: t(LOCALE, "Checkout.getShippingOptions") })
        .click();
      const rates = page.locator('input[name="shipping-rate"]');
      await expect(rates.first()).toBeVisible();
      await rates.last().check();

      const placed = waitForApiJson<PlacedOrder>(page, "POST", "/checkout");
      await page.getByRole("button", { name: t(LOCALE, "Checkout.placeOrder") }).click();
      const response = await placed;
      await expect(
        page.getByRole("heading", { name: t(LOCALE, "Checkout.success.title") }),
      ).toBeVisible();
      return response;
    },
  );

  await test.step("the group status page needs the phone, then lists the graduates", async () => {
    // §13.8: the order number is printed on a confirmation anyone might see; the phone is the
    // credential, and the wrong one is refused exactly as an unknown number is.
    await page.goto(`/${LOCALE}/orders/track`);
    await page.getByLabel(t(LOCALE, "Orders.track.orderNumber")).fill(order.order_number);
    await page.getByLabel(t(LOCALE, "Orders.track.phone")).fill(WRONG_PHONE);
    await page.getByRole("button", { name: t(LOCALE, "Orders.track.submit") }).click();
    await expect(page.locator("main").getByRole("alert")).toHaveText(
      t(LOCALE, "Orders.errors.orders_not_found"),
    );

    await page.getByLabel(t(LOCALE, "Orders.track.phone")).fill(GUEST.customerPhone);
    await page.getByRole("button", { name: t(LOCALE, "Orders.track.submit") }).click();

    // §7's group order status page: the line, and the graduates it was frozen against.
    const units = page.getByText(
      t(LOCALE, "Orders.detail.units", { count: String(names.length + 1) }),
    );
    await expect(units).toBeVisible();
    await units.click();
    for (const name of [...names, CLASSMATE]) {
      await expect(page.getByText(name)).toBeVisible();
    }
  });
});

// §14: "a large share of customers will design on a phone" — and a class link is opened on one
// almost by definition, since it arrives in a message. The page has to be usable at 393 px, which
// in practice means the document must not scroll sideways and the submit button must be reachable.
test("@mobile the class link is usable on a phone", async ({ page, browser }) => {
  await openClassList(page);
  // Two, because `pasteColumn` is the spreadsheet gesture and a one-line clipboard is not one.
  await pasteColumn(page, [NAME_POOL[0], NAME_POOL[1]]);
  await page.getByRole("button", { name: t(LOCALE, "Personalization.save") }).click();
  await expect(page.locator("table").getByRole("textbox")).toHaveCount(2);

  const linkUrl = await page
    .getByRole("textbox", { name: t(LOCALE, "Personalization.share.title") })
    .inputValue();
  const token = tokenOf(linkUrl);

  const classmateContext = await browser.newContext({ viewport: { width: 393, height: 727 } });
  const classmatePage = await classmateContext.newPage();
  try {
    await classmatePage.goto(linkUrl);
    await expect(
      classmatePage.getByRole("heading", { name: t(LOCALE, "ClassLink.title") }),
    ).toBeVisible();
    await expect(classmatePage.locator("header")).toHaveCount(0);

    const overflows = await classmatePage.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflows).toBe(false);

    const stored = await submitName(classmatePage, token, CLASSMATE);
    expect(stored.values[FIELD_KEY]).toBe(CLASSMATE);
    await expect(
      classmatePage.getByRole("heading", { name: t(LOCALE, "ClassLink.doneTitle") }),
    ).toBeVisible();
  } finally {
    await classmateContext.close();
  }
});
