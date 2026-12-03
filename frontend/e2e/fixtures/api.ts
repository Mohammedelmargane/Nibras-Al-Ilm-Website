import type { Page, Response } from "@playwright/test";

import { API_BASE_URL } from "../../playwright.config";

// Reading the API's own bytes, rather than scraping localized prose off the page.
//
// A design id and an order number are identifiers, not copy: they exist in the response the browser
// just received, and pulling them from there keeps the specs from depending on how a sentence is
// worded in either locale. It also means an assertion about *what was saved* is an assertion about
// what the server stored, not about what the canvas happens to be drawing.

/**
 * Wait for the response to the next `method` request to `path` on the API, and return its JSON.
 *
 * Start the wait **before** the action that triggers it, then await it after (see the specs).
 * Matched on the request's path rather than its full URL, so the harness does not care whether the
 * build spells the API host `localhost` or `127.0.0.1`. Non-2xx responses are ignored, so a probe
 * or a rate-limited retry cannot resolve the wait early with the wrong body.
 */
export async function waitForApiJson<T>(page: Page, method: string, path: string): Promise<T> {
  const response = await page.waitForResponse(
    (candidate: Response) =>
      new URL(candidate.url()).pathname === path &&
      candidate.request().method() === method &&
      candidate.ok(),
  );
  return (await response.json()) as T;
}

/**
 * GET a JSON resource from the API on the page's own session (its cookies come with it).
 *
 * Unlike `waitForApiJson` this originates the request, so it needs the API's real base URL —
 * `E2E_API_BASE_URL` has to agree with the `NEXT_PUBLIC_API_BASE_URL` the build was made with, or
 * the session cookie will not be sent.
 */
export async function getApiJson<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(`${API_BASE_URL}${path}`);
  if (!response.ok()) {
    throw new Error(`e2e: GET ${path} → ${response.status()} ${await response.text()}`);
  }
  return (await response.json()) as T;
}

/** What a saved design holds. Only the fields a spec reads back — not a mirror of the schema. */
export type SavedDesign = {
  id: string;
  stole_base_id: number;
  method: string;
  canvas_json: unknown;
};

/** What checkout returns. Same rule: the fields a spec needs to keep going. */
export type PlacedOrder = {
  order_number: string;
  payment_method: string;
};

/**
 * The `text` of every text object in a saved canvas.
 *
 * Note what this is *not*: a print file. Rule 1 — `canvas_json` is the editor's own state, and the
 * only thing this reads out of it is whether the box the customer typed in survived a save and a
 * resume. Nothing here is, or could become, an input to an artefact.
 */
export function canvasTexts(canvasJson: unknown): string[] {
  const objects = (canvasJson as { objects?: unknown[] } | null)?.objects ?? [];
  return objects
    .map((object) => (object as { text?: unknown }).text)
    .filter((text): text is string => typeof text === "string");
}
