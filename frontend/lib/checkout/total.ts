import type { Cart } from "../api/cart";

// The total the customer is shown at checkout, and the number sent as `expected_grand_total`
// (SPEC §4, Hard Rule 2).
//
// **This is deliberately not §4's formula.** It used to be: `CheckoutView` and `OrderSummary` each
// wrote out `subtotal - discount + tax + shipping` independently, so the client held two copies of
// an arithmetic the server owns, with nothing pinning either to it. Both agreed — and would have
// gone on agreeing right up until a term moved.
//
// What the server actually computes at checkout is one addition:
//
//     grand_total = breakdown.grand_total + shipping_cost      (services/checkout.place_order)
//
// and `cart.grand_total` **is** that `breakdown.grand_total`: the cart is quoted with
// `shipping_total=0` (services/pricing.quote), so it carries subtotal, discount and tax already
// summed by the pricing engine and nothing else. Mirroring that line means the client adds one
// server-computed number to another server-computed number, which is not a pricing formula at all
// — it is the same single addition, written once.
//
// Rule 2 is untouched either way: this is a display hint, and `place_order` re-prices from scratch
// and answers 409 with a fresh breakdown if it disagrees.

/**
 * The order total: the cart's server-computed total plus the selected shipping option's cost.
 *
 * `null` shipping means no option is chosen yet — shipping contributes nothing rather than being
 * guessed at, which is what lets the summary render a total before an address is known.
 */
export function orderTotal(cart: Cart, shippingCost: number | null): number {
  return cart.grand_total + (shippingCost ?? 0);
}
