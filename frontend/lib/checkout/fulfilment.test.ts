import { describe, expect, it } from "vitest";

import { paymentMethodsFor } from "./fulfilment";

const OFFERED = ["bank_transfer", "cash_on_delivery", "cash_on_pickup"] as const;

describe("paymentMethodsFor", () => {
  it("offers cash at the door for a delivery, never cash at the counter", () => {
    expect(paymentMethodsFor("delivery", OFFERED)).toEqual(["bank_transfer", "cash_on_delivery"]);
  });

  it("offers cash at the counter for a pickup, never cash at the door", () => {
    expect(paymentMethodsFor("pickup", OFFERED)).toEqual(["bank_transfer", "cash_on_pickup"]);
  });

  it("keeps a method that suits both fulfilments in both lists", () => {
    expect(paymentMethodsFor("delivery", ["bank_transfer"])).toEqual(["bank_transfer"]);
    expect(paymentMethodsFor("pickup", ["bank_transfer"])).toEqual(["bank_transfer"]);
  });
});
