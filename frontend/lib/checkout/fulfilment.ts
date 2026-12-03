import type { PaymentMethod } from "../api/payments";

// How an order leaves the shop (SPEC §10), asked at checkout before anything that depends on it.
//
// **Delivery** is brought to an address, so the address is asked for and a zone's rates priced from
// it. **Pickup** is collected at the shop's counter, so there is no address to ask for (§3 freezes
// none) and no delivery to charge.
export const FULFILMENTS = ["delivery", "pickup"] as const;
export type Fulfilment = (typeof FULFILMENTS)[number];

// Cash is paid where the goods change hands: at the door of a delivery, at the counter of a pickup.
// A cash method belongs to exactly one fulfilment; every other method suits both.
const CASH_METHOD: Record<Fulfilment, PaymentMethod> = {
  delivery: "cash_on_delivery",
  pickup: "cash_on_pickup",
};

/**
 * The payment methods to offer for a fulfilment, in the order `methods` lists them.
 *
 * A display filter, not the rule: the server refuses the other pairing on its own
 * (`checkout.payment_method_mismatch`). This only stops the form from offering a choice that the
 * order would be refused for — "cash on pickup" beside a delivery charge was the complaint.
 */
export function paymentMethodsFor(
  fulfilment: Fulfilment,
  methods: readonly PaymentMethod[],
): PaymentMethod[] {
  const cash = Object.values(CASH_METHOD);
  return methods.filter((method) => !cash.includes(method) || CASH_METHOD[fulfilment] === method);
}
