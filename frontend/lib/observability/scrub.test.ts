import { describe, expect, it } from "vitest";

import { REDACTED, scrubUrl } from "./scrub";

// The twin of `backend/tests/test_observability.py::test_capability_material_is_scrubbed_from_urls`.
// Both tiers must redact the same things: the frontend sends the browser's URL, the backend sends
// the request's, and a token surviving on either side is the same leak.

const TOKEN = "d4f1a9c7b2e6";

describe("scrubUrl", () => {
  it.each([
    `https://nibras.ly/ar/proof/${TOKEN}`,
    `https://nibras.ly/en/proof/${TOKEN}/approve`,
    `https://nibras.ly/ar/class/${TOKEN}`,
    // The API's own, unprefixed shapes — the frontend reports fetch breadcrumbs too.
    `https://api.nibras.ly/proof/${TOKEN}/file`,
    `/ar/class/${TOKEN}`,
  ])("removes the capability token from %s", (url) => {
    const scrubbed = scrubUrl(url);

    expect(scrubbed).not.toContain(TOKEN);
    expect(scrubbed).toContain(REDACTED);
  });

  it("removes a §13.5 storage signature but keeps the object path", () => {
    const scrubbed = scrubUrl("https://nibras.ly/media/assets/9f2c.png?exp=123&sig=deadbeef");

    expect(scrubbed).not.toContain("deadbeef");
    expect(scrubbed).toContain("/media/assets/9f2c.png");
    // Legible, not percent-mangled — the marker has to read as "removed", not "corrupted".
    expect(scrubbed).toContain(`sig=${REDACTED}`);
  });

  it("keeps ordinary URLs untouched", () => {
    // Over-scrubbing costs the reader the one field that says what broke.
    expect(scrubUrl("https://nibras.ly/ar/orders/NB-2026-0001")).toBe(
      "https://nibras.ly/ar/orders/NB-2026-0001",
    );
    expect(scrubUrl("/ar/configure")).toBe("/ar/configure");
    expect(scrubUrl("")).toBe("");
    expect(scrubUrl("not-a-url")).toBe("not-a-url");
  });

  it("preserves whether the URL was absolute or relative", () => {
    expect(scrubUrl(`/ar/proof/${TOKEN}`)).toBe(`/ar/proof/${REDACTED}`);
    expect(scrubUrl(`https://nibras.ly/ar/proof/${TOKEN}`)).toBe(
      `https://nibras.ly/ar/proof/${REDACTED}`,
    );
  });
});
