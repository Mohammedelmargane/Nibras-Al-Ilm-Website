import { describe, expect, it } from "vitest";
import { z } from "zod";

import { compareSchema, normaliseSchema, unwrapZod } from "./compare";
import type { JsonSchema, OpenApiDocument } from "./openapi";

// The comparator is the whole value of the T20 gate, and its failure mode is silence: a checker
// that returns `[]` for shapes it does not understand reports green on the mirrors it checks least.
// So every rule it enforces is pinned here from both sides — a matching pair produces nothing, and
// each specific drift produces exactly its own finding.

const doc = (schemas: Record<string, JsonSchema> = {}): OpenApiDocument => ({
  openapi: "3.1.0",
  paths: {},
  components: { schemas },
});

const nullable = (type: string): JsonSchema => ({ anyOf: [{ type }, { type: "null" }] });

function check(zod: z.ZodTypeAny, schema: JsonSchema, schemas?: Record<string, JsonSchema>) {
  return compareSchema(doc(schemas), zod, schema, "x").map((m) => `${m.path}: ${m.message}`);
}

describe("unwrapZod", () => {
  it("peels the wrappers and reports what they said", () => {
    expect(unwrapZod(z.string().nullable()).nullable).toBe(true);
    expect(unwrapZod(z.string().optional()).optional).toBe(true);
    const both = unwrapZod(z.string().nullable().optional());
    expect([both.nullable, both.optional]).toEqual([true, true]);
    expect(unwrapZod(z.string()).nullable).toBe(false);
  });

  it("resolves a lazy schema to a stable object, so the recursion guard can see it twice", () => {
    const lazy = z.lazy(() => z.object({ a: z.string() }));
    expect(unwrapZod(lazy).node).toBe(unwrapZod(lazy).node);
  });
});

describe("normaliseSchema", () => {
  it("reads Pydantic's `anyOf: [T, null]` as nullable T", () => {
    const result = normaliseSchema(doc(), nullable("string"));
    expect(result.nullable).toBe(true);
    expect(result.node.type).toBe("string");
  });

  it("follows a $ref and remembers what it was called", () => {
    const result = normaliseSchema(doc({ Thing: { type: "object", properties: {} } }), {
      $ref: "#/components/schemas/Thing",
    });
    expect(result.component).toBe("Thing");
    expect(result.node.type).toBe("object");
  });

  it("follows a $ref through a nullable wrapper", () => {
    const result = normaliseSchema(doc({ Thing: { type: "string" } }), {
      anyOf: [{ $ref: "#/components/schemas/Thing" }, { type: "null" }],
    });
    expect([result.nullable, result.component]).toEqual([true, "Thing"]);
  });
});

describe("compareSchema — primitives", () => {
  it("passes a matching pair", () => {
    expect(check(z.string(), { type: "string" })).toEqual([]);
    expect(check(z.boolean(), { type: "boolean" })).toEqual([]);
    expect(check(z.number().int(), { type: "integer" })).toEqual([]);
    expect(check(z.number(), { type: "number" })).toEqual([]);
  });

  it("catches a swapped type", () => {
    expect(check(z.string(), { type: "boolean" })).toEqual([
      "x: the schema sends boolean; the mirror is string",
    ]);
  });

  it("accepts a plain number for an integer, and refuses `.int()` for a float", () => {
    expect(check(z.number(), { type: "integer" })).toEqual([]);
    expect(check(z.number().int(), { type: "number" })).toEqual([
      "x: the schema sends a fractional number; the mirror is `.int()` — a non-integer throws " +
        "ZodError in the browser",
    ]);
  });
});

describe("compareSchema — nullability, both directions", () => {
  it("catches a mirror that would throw on a real null", () => {
    expect(check(z.string(), nullable("string"))).toEqual([
      "x: the schema sends null here; the mirror is not `.nullable()` — a real null throws " +
        "ZodError in the browser",
    ]);
  });

  it("catches a mirror that is nullable where the schema is not", () => {
    expect(check(z.string().nullable(), { type: "string" })).toEqual([
      "x: the mirror is `.nullable()`; the schema never sends null here",
    ]);
  });

  it("passes a matching nullable pair", () => {
    expect(check(z.string().nullable(), nullable("string"))).toEqual([]);
  });
});

describe("compareSchema — objects", () => {
  const shape: JsonSchema = {
    type: "object",
    properties: { a: { type: "string" }, b: { type: "integer" } },
    required: ["a", "b"],
  };

  it("passes an exact mirror", () => {
    expect(check(z.object({ a: z.string(), b: z.number().int() }), shape)).toEqual([]);
  });

  it("catches a field the server sends and the mirror drops", () => {
    expect(check(z.object({ a: z.string() }), shape)).toEqual([
      "x.b: the schema sends this field; the mirror does not declare it, so `z.object` strips it " +
        "and the UI can never see it",
    ]);
  });

  it("catches a field the mirror invents", () => {
    expect(
      check(z.object({ a: z.string(), b: z.number(), c: z.string() }), shape),
    ).toEqual(["x.c: the mirror declares this field; the schema has no such field"]);
  });

  it("catches `.optional()` on a field the schema always sends", () => {
    expect(check(z.object({ a: z.string().optional(), b: z.number() }), shape)).toEqual([
      "x.a: the schema always sends this field; the mirror marks it `.optional()`",
    ]);
  });

  it("allows a required mirror for a field the schema defaults — FastAPI still serialises it", () => {
    const withDefault: JsonSchema = {
      type: "object",
      properties: { a: { type: "array", items: { type: "string" }, default: [] } },
      required: [],
    };
    expect(check(z.object({ a: z.array(z.string()) }), withDefault)).toEqual([]);
  });

  it("recurses, and names the field it found the drift in", () => {
    const nested: JsonSchema = {
      type: "object",
      properties: { inner: { type: "object", properties: { deep: nullable("string") } } },
    };
    expect(check(z.object({ inner: z.object({ deep: z.string() }) }), nested)).toEqual([
      "x.inner.deep: the schema sends null here; the mirror is not `.nullable()` — a real null " +
        "throws ZodError in the browser",
    ]);
  });
});

describe("compareSchema — arrays, records, enums", () => {
  it("recurses into array items", () => {
    expect(check(z.array(z.string()), { type: "array", items: { type: "integer" } })).toEqual([
      "x[]: the schema sends integer; the mirror is string",
    ]);
  });

  it("reads a free-form object as a record and checks its value type", () => {
    const record: JsonSchema = { type: "object", additionalProperties: { type: "string" } };
    expect(check(z.record(z.string(), z.string()), record)).toEqual([]);
    expect(check(z.record(z.string(), z.number()), record)).toEqual([
      "x[key]: the schema sends string; the mirror is number",
    ]);
  });

  it("accepts any record value where the schema says `additionalProperties: true`", () => {
    expect(
      check(z.record(z.string(), z.unknown()), { type: "object", additionalProperties: true }),
    ).toEqual([]);
  });

  it("refuses a typed mirror where the schema is free-form", () => {
    expect(check(z.object({ a: z.string() }), { type: "object", additionalProperties: true })).toEqual(
      ["x: the schema sends a free-form object; the mirror is object"],
    );
  });

  it("compares enum members exactly", () => {
    const members: JsonSchema = { type: "string", enum: ["ok", "warn"] };
    expect(check(z.enum(["ok", "warn"]), members)).toEqual([]);
    expect(check(z.enum(["ok"]), members)).toEqual([
      'x: enum members differ — the schema sends ["ok","warn"], the mirror accepts ["ok"]',
    ]);
    expect(check(z.enum(["ok", "warn", "fail"]), members)).toEqual([
      'x: enum members differ — the schema sends ["ok","warn"], the mirror accepts ["ok","warn","fail"]',
    ]);
  });

  it("reports an open `z.string()` where the schema closes the set", () => {
    expect(check(z.string(), { type: "string", enum: ["ar", "en"] })).toEqual([
      'x: the schema sends one of ["ar","en"]; the mirror is an open `z.string()`, so a value the ' +
        "UI has no branch for parses cleanly",
    ]);
  });

  it("matches a literal against a const", () => {
    expect(check(z.literal("image_dpi"), { const: "image_dpi" })).toEqual([]);
    expect(check(z.literal("other"), { const: "image_dpi" })).toEqual([
      'x: the schema allows ["image_dpi"]; the mirror is the literal "other"',
    ]);
  });
});

describe("compareSchema — wildcards and recursion", () => {
  it("lets `z.unknown()` stand for anything", () => {
    expect(check(z.unknown(), { type: "object", properties: { a: { type: "string" } } })).toEqual([]);
  });

  it("lets an untyped schema (`Any`) stand for anything", () => {
    expect(check(z.object({ a: z.string() }), {})).toEqual([]);
  });

  it("terminates on a self-referencing component", () => {
    type Node = { id: number; children: Node[] };
    const node: z.ZodType<Node> = z.lazy(() =>
      z.object({ id: z.number(), children: z.array(node) }),
    );
    const schemas = {
      Node: {
        type: "object",
        properties: {
          id: { type: "integer" },
          children: { type: "array", items: { $ref: "#/components/schemas/Node" } },
        },
        required: ["id"],
      } as JsonSchema,
    };
    expect(check(node, { $ref: "#/components/schemas/Node" }, schemas)).toEqual([]);
  });

  it("still reports drift inside a recursive shape", () => {
    type Node = { id: string; children: Node[] };
    const node: z.ZodType<Node> = z.lazy(() =>
      z.object({ id: z.string(), children: z.array(node) }),
    );
    const schemas = {
      Node: {
        type: "object",
        properties: {
          id: { type: "integer" },
          children: { type: "array", items: { $ref: "#/components/schemas/Node" } },
        },
        required: ["id"],
      } as JsonSchema,
    };
    expect(check(node, { $ref: "#/components/schemas/Node" }, schemas)).toEqual([
      "x.id: the schema sends integer; the mirror is string",
    ]);
  });
});

describe("compareSchema — refusing to shrug", () => {
  it("throws on a schema type it has never been taught", () => {
    expect(() => check(z.string(), { type: "geometry" })).toThrow(/does not understand/);
  });
});
