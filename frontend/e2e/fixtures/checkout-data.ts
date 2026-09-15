// The guest the checkout spec is. Test data, not product data: no price, colour, style or print
// method name appears here (Rule 4 — those come from database rows, and a spec that named one would
// break the moment the shop edited it, for no reason connected to the code under test).

/**
 * The one seeded product the checkout path buys: a standard product with in-stock variants and a
 * quantity ladder (`backend/scripts/seed.py`). Named by **slug**, which is a stable route segment,
 * rather than by its bilingual display name.
 */
export const STANDARD_PRODUCT_SLUG = "classic-graduation-stole";

/**
 * The seeded `type = upload` product the §9 acceptance buys (phase-7 T8). Named by **slug** for the
 * same reason as its neighbour above, and kept beside it because both answer one question — which
 * seeded product does this spec walk through. Its sizes, its price ladder and the formats it
 * accepts are all shop rows (Rule 4) and none of them is named anywhere in `e2e/`.
 */
export const UPLOAD_PRODUCT_SLUG = "print-your-design";

export const GUEST = {
  customerName: "سالم المرغني",
  // The credential half of §13.8 order lookup — the order number alone must never be enough.
  customerPhone: "0910000001",
  customerEmail: "salem@example.ly",
  recipientName: "سالم المرغني",
  recipientPhone: "0910000002",
  line1: "شارع عمر المختار، مبنى 12",
  // A city in the seeded delivery list (`DELIVERY_CITIES`), chosen from the checkout's city select by
  // its Arabic name — the value the option carries in the `ar` locale. Naming it rather than taking
  // "the first option" keeps the spec off the "other city" row, which asks for a typed name.
  city: "طرابلس",
} as const;

/** A phone that is not the customer's, for the §13.8 refusal check. */
export const WRONG_PHONE = "0999999999";
