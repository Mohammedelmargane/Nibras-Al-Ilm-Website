import { describe, expect, it } from "vitest";

import type { Cart } from "../api/cart";
import { orderTotal } from "./total";

// What these pin is the *shape* of the client's arithmetic, not a number: one addition mirroring
// `services/checkout.place_order`'s `breakdown.grand_total + shipping_cost`, rather than a second
// copy of §4's formula living in the browser.

const cart = (over: Partial<Cart> = {}): Cart =>
  ({
    items: [],
    subtotal: 100_000,
    discount: 10_000,
    coupon_code: null,
    is_rush: false,
    tax: 4_500,
    shipping: 0,
    grand_total: 94_500,
    currency: { code: "LYD", minor_unit_scale: 1000 },
    ...over,
  }) as Cart;

describe("orderTotal", () => {
  it("adds the chosen shipping to the cart's own total", () => {
    expect(orderTotal(cart(), 15_000)).toBe(109_500);
  });

  it("is the cart's total when no shipping option is chosen yet", () => {
    // The summary renders before an address is known; shipping contributes nothing rather than
    // being guessed at.
    expect(orderTotal(cart(), null)).toBe(94_500);
  });

  it("reads the server's total rather than re-deriving it from the parts", () => {
    // The load-bearing assertion. If this ever recomputed `subtotal - discount + tax`, a cart whose
    // grand_total disagreed with its own parts would be silently "corrected" here — and the §4 409
    // exists precisely because the server, not the client, decides which is right. A deliberately
    // inconsistent cart proves the client is reading, not calculating.
    const inconsistent = cart({ grand_total: 777 });
    expect(orderTotal(inconsistent, 0)).toBe(777);
  });

  it("keeps free shipping distinct from no choice", () => {
    // Pickup is a real, zero-cost option (§10); both give the same total here, but only because
    // zero is zero — not because "not chosen" is being treated as free.
    expect(orderTotal(cart(), 0)).toBe(94_500);
  });

  it("stays in integer minor units", () => {
    expect(Number.isInteger(orderTotal(cart(), 15_000))).toBe(true);
  });
});
