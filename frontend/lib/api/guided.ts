import { apiFetch } from "./client";
import { CSRF_HEADER } from "./auth";
import { designSchema, type Design } from "./designs";
import type { PrintMethod } from "./configurator";

// The guided order (backend/app/schemas/guided.py, T43): the stepped alternative to the editor.
//
// **The request is the customer's answers, never geometry.** No coordinates, no sizes, no canvas —
// the server lays the text out on the stole's panels (`services/guided`) and returns an ordinary
// design, which is why this module mirrors no response shape of its own: from here on a guided order
// is a design order, and `lib/api/designs`' schema is the one that describes it.

// Re-exported for the same reason `checkout.ts` re-exports `priceBreakdownSchema`: the T20 contract
// check resolves a call site's mirror through the exports of the module the call is written in, and
// this module's one fetcher answers with a design.
export { designSchema };

export type GuidedSide = {
  /** The side's position in the style's own panel list, as `GET /configurator/stoles` returns it. */
  panel_index: number;
  text: string;
  font_family: string;
  /** The ink colour: a vinyl swatch's hex, or the colour picked for sublimation. */
  fill: string;
  /** Whether this side carries the graduate's name — at most one side, filled from a class list. */
  personalise?: boolean;
};

export type GuidedOrderBody = {
  stole_base_id: number;
  method: PrintMethod;
  sides: GuidedSide[];
  note?: string;
  /** An uploaded logo or sketch, kept as a reference for the shop — never placed on the canvas. */
  reference_asset_id?: string;
};

// A 422 carries either a `guided.*` code (a side this stole does not have, nothing to print) or the
// shared validator's own `design.*` code, which means here exactly what it means in the editor.
export function createDesignFromBrief(
  body: GuidedOrderBody,
  csrfToken: string,
): Promise<Design> {
  return apiFetch("/designs/from-brief", designSchema, {
    method: "POST",
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify(body),
  });
}
