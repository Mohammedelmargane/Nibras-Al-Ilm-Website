import { z } from "zod";

import { API_BASE_URL, apiFetch } from "./client";
import { CSRF_HEADER } from "./auth";
import type { PrintMethod } from "./configurator";

// Zod mirror + fetchers for the T6 design save/resume API (backend/app/schemas/design.py). A design
// is a first-class row enabling save/resume/share (§3). `canvas_json` is `canvas.toJSON()` — a
// re-editing record, never a print file (Rule 1); `thumbnail_url` is a stored URL, never base64
// (§13.3). The routes are CSRF-guarded on writes and session-scoped on reads.

export const designSchema = z.object({
  id: z.string(),
  stole_base_id: z.number().int(),
  method: z.string(),
  canvas_json: z.record(z.string(), z.unknown()),
  thumbnail_url: z.string().nullable(),
  share_token: z.string(),
  created_at: z.string(),
  updated_at: z.string(),
});

export type Design = z.infer<typeof designSchema>;

export type DesignCreateBody = {
  stole_base_id: number;
  method: PrintMethod;
  canvas_json: unknown;
  thumbnail_data_url?: string;
};

// Every save carries the stole and method as they are **now**, not only the canvas (T40). A design
// row is created the moment a template loads, and the cart and checkout read the method and stole
// off that row — so a canvas-only update left a template's sublimation on an order the customer had
// switched to vinyl.
export type DesignUpdateBody = {
  stole_base_id: number;
  method: PrintMethod;
  canvas_json: unknown;
  thumbnail_data_url?: string;
};

// JSON mutation with the CSRF token replayed in the configured header (§13.7), like lib/api/cart.ts.
function jsonInit(method: string, csrfToken: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify(body),
  };
}

// Create a design — server-validated by the T5 validator before the row is written (Rule 3); a 422
// carries a specific `design.*` code.
export function createDesign(body: DesignCreateBody, csrfToken: string): Promise<Design> {
  return apiFetch("/designs", designSchema, jsonInit("POST", csrfToken, body));
}

// Autosave a design (§5.3): its canvas, and the stole and method it is currently on. Not
// re-validated (a draft may be mid-edit); the Rule-3 gate is cart-add / checkout.
export function updateDesign(
  id: string,
  body: DesignUpdateBody,
  csrfToken: string,
): Promise<Design> {
  return apiFetch(`/designs/${encodeURIComponent(id)}`, designSchema, jsonInit("PUT", csrfToken, body));
}

// Start a design from a shop template (§5.7). The **only** thing sent is the template id: the
// server reads that row's stole, method and canvas, copies them into a new design this session
// owns, and re-validates the copy exactly like any other save (Rule 3) — so a 422 here carries a
// specific `design.*` code, and a retired template answers 404 `design.template_not_found`.
export function createDesignFromTemplate(templateId: number, csrfToken: string): Promise<Design> {
  return apiFetch(
    "/designs/from-template",
    designSchema,
    jsonInit("POST", csrfToken, { template_id: templateId }),
  );
}

// Resume a design by id (owner-scoped — a design this session does not own returns 404, like a
// missing one). Session-scoped read, no CSRF.
export function getDesign(id: string): Promise<Design> {
  return apiFetch(`/designs/${encodeURIComponent(id)}`, designSchema);
}

// Unload-survival autosave (§5.3). The spec names `navigator.sendBeacon`, but the PUT is
// CSRF-guarded and sendBeacon cannot set the X-CSRF-Token header — `fetch(keepalive:true)` has the
// same "survives page unload" semantics and can carry the header. Best-effort: fire-and-forget.
export function keepaliveUpdateDesign(
  id: string,
  body: DesignUpdateBody,
  csrfToken: string,
): void {
  void fetch(`${API_BASE_URL}/designs/${encodeURIComponent(id)}`, {
    method: "PUT",
    credentials: "include",
    keepalive: true,
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify(body),
  }).catch(() => {});
}
