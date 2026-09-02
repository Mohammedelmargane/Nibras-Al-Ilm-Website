// The guest the checkout spec is. Test data, not product data: no price, colour, style or print
// method name appears here (Rule 4 — those come from database rows, and a spec that named one would
// break the moment the shop edited it, for no reason connected to the code under test).

/**
 * The one seeded product the checkout path buys: a standard product with in-stock variants and a
 * quantity ladder (`backend/scripts/seed.py`). Named by **slug**, which is a stable route segment,
 * rather than by its bilingual display name.
 */
export const STANDARD_PRODUCT_SLUG = "classic-graduation-stole";

export const GUEST = {
  customerName: "سالم المرغني",
  // The credential half of §13.8 order lookup — the order number alone must never be enough.
  customerPhone: "0910000001",
  customerEmail: "salem@example.ly",
  recipientName: "سالم المرغني",
  recipientPhone: "0910000002",
  line1: "شارع عمر المختار، مبنى 12",
  // Matches a seeded `ShippingZone.regions` entry, so the spec resolves a real regional zone rather
  // than falling through to the national default. `resolve_zone` case-folds and checks both fields.
  city: "طرابلس",
  region: "طرابلس",
} as const;

/** A phone that is not the customer's, for the §13.8 refusal check. */
export const WRONG_PHONE = "0999999999";
