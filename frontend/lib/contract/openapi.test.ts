import { describe, expect, it } from "vitest";

import {
  findOperation,
  methodsFor,
  normalisePath,
  queryParameterNames,
  resolveRef,
  responseAtStatus,
  successResponse,
  type OpenApiDocument,
} from "./openapi";

const doc: OpenApiDocument = {
  openapi: "3.1.0",
  paths: {
    "/catalogue/products/{slug}": {
      get: {
        parameters: [
          { name: "slug", in: "path", required: true },
          { name: "locale", in: "query" },
        ],
        responses: {
          "200": {
            content: { "application/json": { schema: { $ref: "#/components/schemas/Product" } } },
          },
          "422": { content: { "application/json": { schema: { type: "object" } } } },
        },
      },
    },
    "/admin/products/{product_id}/images/{image_id}": {
      delete: { responses: { "204": {}, "422": { content: {} } } },
    },
    "/checkout": {
      post: {
        responses: {
          "201": {
            content: { "application/json": { schema: { $ref: "#/components/schemas/Order" } } },
          },
          "409": {
            content: { "application/json": { schema: { $ref: "#/components/schemas/Conflict" } } },
          },
        },
      },
    },
  },
  components: { schemas: { Product: { type: "object" }, Order: {}, Conflict: {} } },
};

describe("normalisePath", () => {
  it("erases parameter names, so the two tiers only have to agree on shape", () => {
    expect(normalisePath("/catalogue/products/{slug}")).toBe("/catalogue/products/{}");
    expect(normalisePath("/admin/products/{product_id}/images/{image_id}")).toBe(
      "/admin/products/{}/images/{}",
    );
    expect(normalisePath("/meta")).toBe("/meta");
  });
});

describe("findOperation", () => {
  it("matches a client path against the route template", () => {
    const found = findOperation(doc, "GET", "/catalogue/products/{}");
    expect(found?.path).toBe("/catalogue/products/{slug}");
  });

  it("is case-insensitive about the verb", () => {
    expect(findOperation(doc, "get", "/catalogue/products/{}")).not.toBeNull();
  });

  it("returns null for the wrong verb, and names the ones that exist", () => {
    expect(findOperation(doc, "POST", "/catalogue/products/{}")).toBeNull();
    expect(methodsFor(doc, "/catalogue/products/{}")).toEqual(["get"]);
  });

  it("returns null for a path the document does not have", () => {
    expect(findOperation(doc, "GET", "/nope")).toBeNull();
    expect(methodsFor(doc, "/nope")).toEqual([]);
  });

  it("does not confuse two paths of different depth", () => {
    expect(findOperation(doc, "DELETE", "/admin/products/{}")).toBeNull();
  });
});

describe("successResponse", () => {
  it("finds the JSON body of the lowest 2xx", () => {
    const operation = findOperation(doc, "POST", "/checkout")!.operation;
    const response = successResponse(operation);
    expect(response.kind).toBe("json");
    expect(response.kind === "json" && response.status).toBe("201");
  });

  it("reports a 204 as an empty body, which is what makes `z.unknown()` honest there", () => {
    const operation = findOperation(doc, "DELETE", "/admin/products/{}/images/{}")!.operation;
    expect(successResponse(operation)).toEqual({ kind: "empty", status: "204" });
  });

  it("ignores the 4xx responses when looking for the success shape", () => {
    const operation = findOperation(doc, "GET", "/catalogue/products/{}")!.operation;
    const response = successResponse(operation);
    expect(response.kind === "json" && response.schema.$ref).toBe("#/components/schemas/Product");
  });

  it("reports a missing 2xx rather than inventing one", () => {
    expect(successResponse({ responses: { "404": {} } })).toEqual({ kind: "missing" });
  });
});

describe("responseAtStatus", () => {
  it("pins a named status, which is how the §4 409 is checked", () => {
    const operation = findOperation(doc, "POST", "/checkout")!.operation;
    const response = responseAtStatus(operation, "409");
    expect(response.kind === "json" && response.schema.$ref).toBe("#/components/schemas/Conflict");
  });

  it("reports a status the route does not declare", () => {
    const operation = findOperation(doc, "POST", "/checkout")!.operation;
    expect(responseAtStatus(operation, "418")).toEqual({ kind: "missing" });
  });
});

describe("queryParameterNames", () => {
  it("returns the query parameters only, never the path ones", () => {
    const operation = findOperation(doc, "GET", "/catalogue/products/{}")!.operation;
    expect([...queryParameterNames(operation)]).toEqual(["locale"]);
  });
});

describe("resolveRef", () => {
  it("returns the component and its name", () => {
    expect(resolveRef(doc, "#/components/schemas/Product").name).toBe("Product");
  });

  it("throws on a ref the document does not define", () => {
    expect(() => resolveRef(doc, "#/components/schemas/Missing")).toThrow(/does not define/);
  });

  it("throws on a ref shape this API never emits", () => {
    expect(() => resolveRef(doc, "external.json#/Thing")).toThrow(/unsupported \$ref/);
  });
});
