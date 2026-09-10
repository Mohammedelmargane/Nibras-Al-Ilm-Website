import { describe, expect, it } from "vitest";

import { collectCallSites, collectParseSites } from "./callsites";

// The extractor decides *what gets checked at all*, so its failure mode is the same silence the
// comparator's is: a call shape it cannot read is a mirror nobody compares. Every form the real
// `lib/api/*.ts` files use is pinned here, and the forms it cannot read are pinned as throwing
// rather than as returning nothing.

const wrap = (body: string) => `import { apiFetch, queryString } from "./client";\n${body}\n`;

describe("collectCallSites — the path", () => {
  it("reads a string literal", () => {
    const [site] = collectCallSites("a.ts", wrap(`apiFetch("/meta", metaSchema);`));
    expect([site.path, site.method, site.schemaExpression]).toEqual(["/meta", "GET", "metaSchema"]);
    expect(site.queryKeys).toEqual([]);
  });

  it("collapses a path parameter to `{}`", () => {
    const [site] = collectCallSites(
      "a.ts",
      wrap("apiFetch(`/orders/${encodeURIComponent(n)}/receipt`, s);"),
    );
    expect(site.path).toBe("/orders/{}/receipt");
  });

  it("collapses several, including a bare interpolated id", () => {
    const [site] = collectCallSites(
      "a.ts",
      wrap("apiFetch(`/admin/products/${p}/variants/${v}`, s);"),
    );
    expect(site.path).toBe("/admin/products/{}/variants/{}");
  });

  it("lifts a trailing queryString out of the path and keeps its keys", () => {
    const [site] = collectCallSites(
      "a.ts",
      wrap("apiFetch(`/cart${queryString({ locale })}`, s);"),
    );
    expect([site.path, site.queryKeys]).toEqual(["/cart", ["locale"]]);
  });

  it("keeps a renamed query key, which is the drift worth catching", () => {
    const [site] = collectCallSites(
      "a.ts",
      wrap("apiFetch(`/admin/reports${queryString({ from, to, granularity })}`, s);"),
    );
    expect(site.queryKeys).toEqual(["from", "to", "granularity"]);
  });

  it("reports null keys — not an empty list — for a query string built elsewhere", () => {
    const [site] = collectCallSites("a.ts", wrap("apiFetch(`/admin/orders${query}`, s);"));
    expect([site.path, site.queryKeys]).toEqual(["/admin/orders", null]);
  });

  it("drops a literal `?` written before an opaque query string", () => {
    const [site] = collectCallSites(
      "a.ts",
      wrap("apiFetch(`/assets/${encodeURIComponent(id)}/dpi-report?${query}`, s);"),
    );
    expect(site.path).toBe("/assets/{}/dpi-report");
  });

  it("refuses a path it cannot read rather than skipping the call", () => {
    expect(() => collectCallSites("a.ts", wrap("apiFetch(buildPath(id), s);"))).toThrow(
      /not a literal the check can read/,
    );
  });
});

describe("collectCallSites — the method", () => {
  it("defaults to GET with no init", () => {
    expect(collectCallSites("a.ts", wrap('apiFetch("/x", s);'))[0].method).toBe("GET");
  });

  it("reads a literal `method` from an object init", () => {
    const source = wrap('apiFetch("/x", s, { method: "DELETE", headers: {} });');
    expect(collectCallSites("a.ts", source)[0].method).toBe("DELETE");
  });

  it("defaults to GET for an init that sets no method", () => {
    expect(collectCallSites("a.ts", wrap('apiFetch("/x", s, { headers: {} });'))[0].method).toBe(
      "GET",
    );
  });

  it("reads the method through the csrfJson / jsonInit helpers", () => {
    expect(
      collectCallSites("a.ts", wrap('apiFetch("/x", s, csrfJson("POST", t, p));'))[0].method,
    ).toBe("POST");
    expect(
      collectCallSites("a.ts", wrap('apiFetch("/x", s, jsonInit("PUT", t, p));'))[0].method,
    ).toBe("PUT");
  });

  it("refuses an init helper it does not know, rather than assuming GET", () => {
    expect(() => collectCallSites("a.ts", wrap('apiFetch("/x", s, someOtherInit("POST"));'))).toThrow(
      /not statically readable/,
    );
  });

  it("refuses a computed method", () => {
    expect(() => collectCallSites("a.ts", wrap('apiFetch("/x", s, { method: verb });'))).toThrow(
      /not statically readable/,
    );
  });
});

describe("collectCallSites — directives", () => {
  it("picks up a bespoke fetcher pinned to a route and a status", () => {
    const source = wrap(`
function f(body) {
  // contract: POST /checkout 409
  return envelopeSchema.safeParse(body);
}`);
    const [site] = collectCallSites("a.ts", source);
    expect([site.method, site.path, site.status, site.origin, site.schemaExpression]).toEqual([
      "POST",
      "/checkout",
      "409",
      "directive",
      "envelopeSchema",
    ]);
  });

  it("defaults the status when the directive names none", () => {
    const source = wrap(`
// contract: POST /checkout
const x = responseSchema.parse(body);`);
    expect(collectCallSites("a.ts", source)[0].status).toBeNull();
  });

  it("does not turn a `contract: internal` parse into a call site", () => {
    const source = wrap(`
// contract: internal — a sub-shape of an untyped column
const x = shapeSchema.safeParse(row.blob);`);
    expect(collectCallSites("a.ts", source)).toEqual([]);
  });

  it("refuses a directive it cannot read", () => {
    const source = wrap(`
// contract: probably fine
const x = s.parse(body);`);
    expect(() => collectCallSites("a.ts", source)).toThrow(/unreadable "contract:" directive/);
  });
});

describe("collectParseSites", () => {
  const source = wrap(`
function f(body, row) {
  // contract: POST /checkout 201
  const a = okSchema.parse(body);
  // contract: internal — the column is generic
  const b = shapeSchema.safeParse(row.blob);
  const c = strayShapeSchema.parse(body);
  return [a, b, c];
}`);

  it("labels each parse with what accounts for it", () => {
    expect(
      collectParseSites("a.ts", source).map((s) => [s.schemaExpression, s.disposition]),
    ).toEqual([
      ["okSchema", "annotated"],
      ["shapeSchema", "internal"],
      ["strayShapeSchema", "bare"],
    ]);
  });

  it("keeps the reason a parse was declared out of scope", () => {
    const internal = collectParseSites("a.ts", source).find((s) => s.disposition === "internal");
    expect(internal?.reason).toBe("the column is generic");
  });
});
