import { expect, type Page } from "@playwright/test";

import { waitForApiJson, type PlacedOrder } from "./api";
import { GUEST } from "./checkout-data";
import { t, type Locale } from "./messages";

// Walking a cart through §10's guest checkout, for the specs whose subject is what happens
// **either side** of it (phase-7 T8).
//
// **`checkout.spec.ts` deliberately does not use this.** There the address form, the shipping
// resolve and the §13.8 lookup are the things under test, and each step carries its own assertion
// about what checkout itself did; folding them into a helper would hide the subject of that spec
// inside a fixture. Here the subject is §9's upload line, and checkout is the road it travels — so
// this asserts only enough to fail loudly at the step that broke, and returns the server's order.
//
// Rule 2: no money is read, entered or asserted anywhere in this file. The zone, its rates and
// every total are the server's (`checkout.spec.ts` states the reasoning in full).

/**
 * Fill the guest address, take a real delivery rate, and place the order.
 *
 * Assumes the cart already holds what the caller put in it and the browser is anywhere — it
 * navigates to the cart itself. Delivery is chosen, so the address is asked for. The shipping rate
 * is chosen **positionally** (the last delivery rate) because zones and rates are database rows: a
 * spec that named one would break the day the shop edited it, for no reason to do with the code.
 */
export async function placeGuestOrder(page: Page, locale: Locale): Promise<PlacedOrder> {
  await page.goto(`/${locale}/cart`);
  await page.getByRole("link", { name: t(locale, "Cart.checkout") }).click();
  await expect(page.getByRole("heading", { name: t(locale, "Checkout.title") })).toBeVisible();

  await page.getByLabel(t(locale, "Checkout.fields.customerName")).fill(GUEST.customerName);
  await page.getByLabel(t(locale, "Checkout.fields.customerPhone")).fill(GUEST.customerPhone);
  await page.getByLabel(t(locale, "Checkout.fields.customerEmail")).fill(GUEST.customerEmail);
  await page.getByRole("radio", { name: t(locale, "Checkout.fulfilment.delivery") }).check();
  await page.getByLabel(t(locale, "Checkout.fields.recipientName")).fill(GUEST.recipientName);
  await page.getByLabel(t(locale, "Checkout.fields.recipientPhone")).fill(GUEST.recipientPhone);
  await page.getByLabel(t(locale, "Checkout.fields.line1")).fill(GUEST.line1);
  await page.getByLabel(t(locale, "Checkout.fields.city")).fill(GUEST.city);
  await page.getByLabel(t(locale, "Checkout.fields.region")).fill(GUEST.region);
  await page.getByRole("button", { name: t(locale, "Checkout.getShippingOptions") }).click();

  const rates = page.locator('input[name="shipping-rate"]');
  await expect(rates.first()).toBeVisible();
  await rates.last().check();

  const placed = waitForApiJson<PlacedOrder>(page, "POST", "/checkout");
  await page.getByRole("button", { name: t(locale, "Checkout.placeOrder") }).click();
  const order = await placed;

  await expect(
    page.getByRole("heading", { name: t(locale, "Checkout.success.title") }),
  ).toBeVisible();
  await expect(page.getByText(order.order_number)).toBeVisible();
  return order;
}
