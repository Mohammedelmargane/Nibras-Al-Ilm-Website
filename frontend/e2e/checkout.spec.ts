import { expect, test } from "@playwright/test";

import { waitForApiJson, type PlacedOrder } from "./fixtures/api";
import { GUEST, STANDARD_PRODUCT_SLUG, WRONG_PHONE } from "./fixtures/checkout-data";
import { t } from "./fixtures/messages";

// The §15 Phase-2 acceptance, driven in a browser: "a guest completes a purchase of a standard
// product end to end, receives an order number, and tracks the order by number plus phone."
//
// Run in `ar`, the default locale, so the form the customer actually fills is the RTL one. Money is
// never asserted as a value — the server computes every figure (Rule 2) and pytest owns whether the
// arithmetic is right; what a browser spec can prove is that the figure the server sent is the one
// the page puts on screen, and that the flow completes.

const LOCALE = "ar";

test("a guest buys a standard product and tracks the order by number plus phone", async ({
  page,
}) => {
  await test.step("the product page opens RTL with a purchasable variant", async () => {
    await page.goto(`/${LOCALE}/product/${STANDARD_PRODUCT_SLUG}`);
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(page.getByLabel(t(LOCALE, "Product.chooseOption"))).toBeVisible();
  });

  await test.step("adding two to the cart succeeds", async () => {
    // Two, not one: it crosses no tier boundary in the seeded ladder, but it does prove the quantity
    // the customer typed is the quantity that is priced and frozen, rather than an assumed 1.
    await page.getByLabel(t(LOCALE, "Product.quantity")).fill("2");
    await page.getByRole("button", { name: t(LOCALE, "Product.addToCart") }).click();
    await expect(page.getByText(t(LOCALE, "Product.added"))).toBeVisible();
  });

  await test.step("the cart shows the line and leads to checkout", async () => {
    await page.goto(`/${LOCALE}/cart`);
    // Scoped to `main`: Next's route announcer is a permanent `role="alert"` outside it, so an
    // unscoped query never reaches zero on any page in this app.
    await expect(page.locator("main").getByRole("alert")).toHaveCount(0);
    await expect(page.getByText(t(LOCALE, "Cart.grandTotal"))).toBeVisible();
    await page.getByRole("link", { name: t(LOCALE, "Cart.checkout") }).click();
    await expect(page.getByRole("heading", { name: t(LOCALE, "Checkout.title") })).toBeVisible();
  });

  await test.step("the address resolves shipping options", async () => {
    await page.getByLabel(t(LOCALE, "Checkout.fields.customerName")).fill(GUEST.customerName);
    await page.getByLabel(t(LOCALE, "Checkout.fields.customerPhone")).fill(GUEST.customerPhone);
    await page.getByLabel(t(LOCALE, "Checkout.fields.customerEmail")).fill(GUEST.customerEmail);
    // Delivery is what asks for the address; pickup never shows it.
    await page.getByRole("radio", { name: t(LOCALE, "Checkout.fulfilment.delivery") }).check();
    await page.getByLabel(t(LOCALE, "Checkout.fields.recipientName")).fill(GUEST.recipientName);
    await page.getByLabel(t(LOCALE, "Checkout.fields.recipientPhone")).fill(GUEST.recipientPhone);
    await page.getByLabel(t(LOCALE, "Checkout.fields.line1")).fill(GUEST.line1);
    await page.getByLabel(t(LOCALE, "Checkout.fields.city")).fill(GUEST.city);
    await page.getByLabel(t(LOCALE, "Checkout.fields.region")).fill(GUEST.region);

    await page.getByRole("button", { name: t(LOCALE, "Checkout.getShippingOptions") }).click();

    // The zone and its rates are database rows (Rule 4), so the spec asserts that *some* option came
    // back for a real address, never which ones. Pickup is not among a delivery's options, so the
    // last is a delivery rate and the summary carries a real shipping cost.
    const rates = page.locator('input[name="shipping-rate"]');
    await expect(rates.first()).toBeVisible();
    await rates.last().check();
  });

  const order = await test.step(
    "the order is placed and returns an order number",
    async (): Promise<PlacedOrder> => {
      // Bank transfer is the default and §10's dominant flow; leaving it selected is the happy path.
      await expect(page.getByRole("heading", { name: t(LOCALE, "Checkout.sections.summary") })).toBeVisible();

      const placed = waitForApiJson<PlacedOrder>(page, "POST", "/checkout");
      await page.getByRole("button", { name: t(LOCALE, "Checkout.placeOrder") }).click();
      const response = await placed;

      await expect(page.getByRole("heading", { name: t(LOCALE, "Checkout.success.title") })).toBeVisible();
      await expect(page.getByText(response.order_number)).toBeVisible();
      // §10: a bank-transfer order shows the shop's account details, which are Setting rows.
      await expect(page.getByText(t(LOCALE, "Checkout.success.bankDetailsTitle"))).toBeVisible();
      return response;
    },
  );

  await test.step("the order number alone does not open the order", async () => {
    // §13.8: guest lookup requires the order number **plus** the phone used at checkout. The number
    // is printed on a confirmation anyone might see; the phone is the credential.
    await page.goto(`/${LOCALE}/orders/track`);
    await page.getByLabel(t(LOCALE, "Orders.track.orderNumber")).fill(order.order_number);
    await page.getByLabel(t(LOCALE, "Orders.track.phone")).fill(WRONG_PHONE);
    await page.getByRole("button", { name: t(LOCALE, "Orders.track.submit") }).click();
    await expect(page.locator("main").getByRole("alert")).toHaveText(
      t(LOCALE, "Orders.errors.orders_not_found"),
    );
  });

  await test.step("number plus phone opens the order", async () => {
    await page.getByLabel(t(LOCALE, "Orders.track.phone")).fill(GUEST.customerPhone);
    await page.getByRole("button", { name: t(LOCALE, "Orders.track.submit") }).click();
    // The status chip, label and value together: the value alone also appears in the §8 timeline
    // below it, and the label alone is a prefix of the timeline's own heading.
    await expect(
      page.getByText(
        `${t(LOCALE, "Orders.detail.status")}: ${t(LOCALE, "Orders.status.awaiting_payment")}`,
      ),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "Orders.detail.items") }),
    ).toBeVisible();
  });
});

// §10's in-store pickup, as the product owner described it: collecting at the shop is chosen before
// any address is asked for, asks for none, and is paid for at the counter — never with a delivery
// charge, and never with cash on delivery beside it. The pickup rate itself is a database row
// (Rule 4); the spec asserts that one is offered and selected, not what it is called.
test("a guest collecting in store is asked for no address and pays at the counter", async ({
  page,
}) => {
  // Payment radios are addressed inside their own group, because a method's label and a fulfilment's
  // label can share words ("pickup") and a bare role query would match both.
  const paymentRadio = (key: string) =>
    page
      .getByRole("radio", { name: t(LOCALE, key) })
      .and(page.locator('input[name="payment-method"]'));

  await test.step("a standard product goes into the cart", async () => {
    await page.goto(`/${LOCALE}/product/${STANDARD_PRODUCT_SLUG}`);
    await page.getByRole("button", { name: t(LOCALE, "Product.addToCart") }).click();
    await expect(page.getByText(t(LOCALE, "Product.added"))).toBeVisible();
    await page.goto(`/${LOCALE}/checkout`);
    await expect(page.getByRole("heading", { name: t(LOCALE, "Checkout.title") })).toBeVisible();
    await page.getByLabel(t(LOCALE, "Checkout.fields.customerName")).fill(GUEST.customerName);
    await page.getByLabel(t(LOCALE, "Checkout.fields.customerPhone")).fill(GUEST.customerPhone);
  });

  await test.step("choosing pickup asks for no address and offers no cash on delivery", async () => {
    await page
      .getByRole("radio", { name: t(LOCALE, "Checkout.fulfilment.pickup") })
      .and(page.locator('input[name="fulfilment"]'))
      .check();
    // The pickup options arrive without an address, and the first is selected for the customer.
    await expect(page.locator('input[name="shipping-rate"]').first()).toBeChecked();
    await expect(page.getByLabel(t(LOCALE, "Checkout.fields.line1"))).toHaveCount(0);
    await expect(paymentRadio("Checkout.payment.cash_on_delivery")).toHaveCount(0);
    await expect(paymentRadio("Checkout.payment.cash_on_pickup")).toBeVisible();
  });

  await test.step("the order is placed as cash on pickup", async () => {
    await paymentRadio("Checkout.payment.cash_on_pickup").check();
    const placed = waitForApiJson<PlacedOrder>(page, "POST", "/checkout");
    await page.getByRole("button", { name: t(LOCALE, "Checkout.placeOrder") }).click();
    const response = await placed;
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "Checkout.success.title") }),
    ).toBeVisible();
    expect(response.payment_method).toBe("cash_on_pickup");
  });
});
