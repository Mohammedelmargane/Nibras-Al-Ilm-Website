// Comparing one Zod mirror with one JSON-Schema shape from the OpenAPI document (phase-7 T20).
//
// Pure: a Zod schema and a schema node in, a list of mismatches out. It decides nothing about
// business meaning — it never asks whether a price is right or a colour exists (Rules 2, 4). It
// asks one question, in both directions: *does the mirror describe the bytes this endpoint sends?*
//
// **Both directions matter, and for different reasons.** A field the server sends that the mirror
// does not declare is silently dropped by `z.object` — the UI simply cannot see it, which is how
// `OrderItemOut.artwork` shipped with nothing rendering it. A field the mirror declares that the
// server does not send throws `ZodError` in a customer's browser. Under-permissive nullability is
// the second of those; over-permissive nullability is not a live failure, but it is drift, and drift
// that is tolerated is drift that hides the next one — so it is reported too.
//
// The Zod vocabulary here is deliberately the vocabulary the mirrors actually use. An unrecognised
// node fails loudly rather than passing: a checker that shrugs at what it does not understand
// reports green for the shapes it understands least.

import { ZodFirstPartyTypeKind, type ZodTypeAny } from "zod";

import { resolveRef, type JsonSchema, type OpenApiDocument } from "./openapi";

export type Mismatch = {
  /** Dotted position inside the shape, e.g. `ProductDetail.category.slug`. */
  path: string;
  message: string;
};

type Def = { typeName: ZodFirstPartyTypeKind; [key: string]: unknown };

function defOf(schema: ZodTypeAny): Def {
  return (schema as unknown as { _def: Def })._def;
}

/** A Zod node with its wrappers peeled off, and what those wrappers said. */
type Unwrapped = { node: ZodTypeAny; nullable: boolean; optional: boolean };

// `z.lazy(() => …)` builds a fresh schema on every call, so the recursion guard would never see the
// same object twice. Memoising by the lazy node makes the resolved schema a stable identity.
const lazyCache = new WeakMap<object, ZodTypeAny>();

function resolveLazy(schema: ZodTypeAny): ZodTypeAny {
  const cached = lazyCache.get(schema as unknown as object);
  if (cached) return cached;
  const resolved = (defOf(schema).getter as () => ZodTypeAny)();
  lazyCache.set(schema as unknown as object, resolved);
  return resolved;
}

export function unwrapZod(schema: ZodTypeAny): Unwrapped {
  let node = schema;
  let nullable = false;
  let optional = false;

  for (;;) {
    const def = defOf(node);
    switch (def.typeName) {
      case ZodFirstPartyTypeKind.ZodNullable:
        nullable = true;
        node = def.innerType as ZodTypeAny;
        break;
      case ZodFirstPartyTypeKind.ZodOptional:
        optional = true;
        node = def.innerType as ZodTypeAny;
        break;
      case ZodFirstPartyTypeKind.ZodDefault:
      case ZodFirstPartyTypeKind.ZodCatch:
        optional = true;
        node = def.innerType as ZodTypeAny;
        break;
      case ZodFirstPartyTypeKind.ZodReadonly:
        node = def.innerType as ZodTypeAny;
        break;
      case ZodFirstPartyTypeKind.ZodLazy:
        node = resolveLazy(node);
        break;
      case ZodFirstPartyTypeKind.ZodEffects:
        node = def.schema as ZodTypeAny;
        break;
      default:
        return { node, nullable, optional };
    }
  }
}

/** A schema node with `$ref` followed and `anyOf: [T, null]` read as *nullable T*. */
type Normalised = { node: JsonSchema; nullable: boolean; component: string | null };

export function normaliseSchema(doc: OpenApiDocument, schema: JsonSchema): Normalised {
  let node = schema;
  let nullable = false;
  let component: string | null = null;

  for (;;) {
    if (node.$ref) {
      const resolved = resolveRef(doc, node.$ref);
      component = resolved.name;
      node = resolved.schema;
      continue;
    }
    // Pydantic v2 renders `X | None` as `anyOf: [X, {"type": "null"}]`.
    if (node.anyOf) {
      const nulls = node.anyOf.filter((member) => member.type === "null");
      const rest = node.anyOf.filter((member) => member.type !== "null");
      if (nulls.length > 0 && rest.length === 1) {
        nullable = true;
        node = rest[0];
        continue;
      }
    }
    // `type: ["string", "null"]` — the other spelling of the same thing.
    if (Array.isArray(node.type) && node.type.includes("null")) {
      const rest = node.type.filter((t) => t !== "null");
      if (rest.length === 1) {
        nullable = true;
        node = { ...node, type: rest[0] };
        continue;
      }
    }
    return { node, nullable, component };
  }
}

/** `Any` on the schema side: Pydantic emits `{}` for an untyped value. */
function isAnySchema(node: JsonSchema): boolean {
  return (
    node.type === undefined &&
    node.enum === undefined &&
    node.const === undefined &&
    node.properties === undefined &&
    node.items === undefined &&
    node.additionalProperties === undefined &&
    node.anyOf === undefined
  );
}

function describeSchema(node: JsonSchema, component: string | null): string {
  if (component) return component;
  if (node.const !== undefined) return `const ${JSON.stringify(node.const)}`;
  if (node.enum) return `enum ${JSON.stringify(node.enum)}`;
  if (typeof node.type === "string") return node.type;
  return JSON.stringify(node).slice(0, 80);
}

function describeZod(node: ZodTypeAny): string {
  return String(defOf(node).typeName).replace(/^Zod/, "").toLowerCase();
}

type Context = {
  doc: OpenApiDocument;
  /** `(component, mirror)` pairs already compared — cuts the CategoryNode ↔ children cycle. */
  seen: Set<string>;
  ids: WeakMap<object, number>;
  next: { value: number };
};

function idOf(context: Context, schema: ZodTypeAny): number {
  const key = schema as unknown as object;
  const existing = context.ids.get(key);
  if (existing !== undefined) return existing;
  const id = context.next.value++;
  context.ids.set(key, id);
  return id;
}

/**
 * Compare a Zod mirror with a schema node.
 *
 * `path` is the caller's label for where this sits, and appears verbatim in every message.
 */
export function compareSchema(
  doc: OpenApiDocument,
  zod: ZodTypeAny,
  schema: JsonSchema,
  path: string,
): Mismatch[] {
  const context: Context = { doc, seen: new Set(), ids: new WeakMap(), next: { value: 0 } };
  return compare(context, zod, schema, path);
}

function compare(
  context: Context,
  zodSchema: ZodTypeAny,
  jsonSchema: JsonSchema,
  path: string,
): Mismatch[] {
  const zod = unwrapZod(zodSchema);
  const json = normaliseSchema(context.doc, jsonSchema);
  const kind = defOf(zod.node).typeName;

  const mismatches: Mismatch[] = [];

  if (zod.nullable !== json.nullable) {
    mismatches.push({
      path,
      message: json.nullable
        ? "the schema sends null here; the mirror is not `.nullable()` — a real null throws ZodError " +
          "in the browser"
        : "the mirror is `.nullable()`; the schema never sends null here",
    });
  }

  // `z.unknown()` / `z.any()` mirror nothing on purpose; the schema's `{}` describes nothing on
  // purpose. Either one ends the comparison — but only its own side's questions.
  if (
    kind === ZodFirstPartyTypeKind.ZodUnknown ||
    kind === ZodFirstPartyTypeKind.ZodAny ||
    isAnySchema(json.node)
  ) {
    return mismatches;
  }

  if (json.component) {
    const key = `${json.component}#${idOf(context, zod.node)}`;
    if (context.seen.has(key)) return mismatches;
    context.seen.add(key);
  }

  const node = json.node;
  const type = Array.isArray(node.type) ? node.type[0] : node.type;

  if (node.const !== undefined || node.enum !== undefined) {
    return [...mismatches, ...compareEnum(zod.node, node, path)];
  }

  switch (type) {
    case "object":
      return [...mismatches, ...compareObject(context, zod.node, node, path)];
    case "array":
      return [...mismatches, ...compareArray(context, zod.node, node, path)];
    case "string":
      return [...mismatches, ...expectKind(zod.node, ZodFirstPartyTypeKind.ZodString, node, path)];
    case "boolean":
      return [...mismatches, ...expectKind(zod.node, ZodFirstPartyTypeKind.ZodBoolean, node, path)];
    case "integer":
    case "number":
      return [...mismatches, ...compareNumber(zod.node, node, type, path)];
    default:
      throw new Error(
        `${path}: the contract check does not understand schema type "${String(type)}". ` +
          `Teach compare.ts about it rather than letting it pass unchecked.`,
      );
  }
}

function expectKind(
  zod: ZodTypeAny,
  expected: ZodFirstPartyTypeKind,
  node: JsonSchema,
  path: string,
): Mismatch[] {
  if (defOf(zod).typeName === expected) return [];
  return [
    {
      path,
      message: `the schema sends ${describeSchema(node, null)}; the mirror is ${describeZod(zod)}`,
    },
  ];
}

function compareNumber(
  zod: ZodTypeAny,
  node: JsonSchema,
  type: string,
  path: string,
): Mismatch[] {
  const mismatches = expectKind(zod, ZodFirstPartyTypeKind.ZodNumber, node, path);
  if (mismatches.length > 0) return mismatches;

  // `.int()` against a schema `number` is a live refusal: the server sends 1.5, Zod rejects it.
  // The other way round is harmless — every integer is a number — so it is not reported.
  const checks = (defOf(zod).checks ?? []) as { kind: string }[];
  if (type === "number" && checks.some((check) => check.kind === "int")) {
    return [
      {
        path,
        message:
          "the schema sends a fractional number; the mirror is `.int()` — a non-integer throws " +
          "ZodError in the browser",
      },
    ];
  }
  return [];
}

function compareEnum(zod: ZodTypeAny, node: JsonSchema, path: string): Mismatch[] {
  const allowed = node.const !== undefined ? [node.const] : (node.enum ?? []);
  const def = defOf(zod);

  if (def.typeName === ZodFirstPartyTypeKind.ZodLiteral) {
    if (allowed.length === 1 && allowed[0] === def.value) return [];
    return [
      {
        path,
        message:
          `the schema allows ${JSON.stringify(allowed)}; the mirror is the literal ` +
          `${JSON.stringify(def.value)}`,
      },
    ];
  }

  if (def.typeName === ZodFirstPartyTypeKind.ZodEnum) {
    const mirrored = def.values as string[];
    const missing = allowed.filter((value) => !mirrored.includes(value as string));
    const extra = mirrored.filter((value) => !allowed.includes(value));
    if (missing.length === 0 && extra.length === 0) return [];
    return [
      {
        path,
        message:
          `enum members differ — the schema sends ${JSON.stringify(allowed)}, the mirror accepts ` +
          `${JSON.stringify(mirrored)}`,
      },
    ];
  }

  // A plain `z.string()` where the schema constrains the values is looser than the wire, not
  // broken by it. It is still drift: the union the UI switches on has stopped being a union.
  if (def.typeName === ZodFirstPartyTypeKind.ZodString) {
    return [
      {
        path,
        message:
          `the schema sends one of ${JSON.stringify(allowed)}; the mirror is an open ` +
          "`z.string()`, so a value the UI has no branch for parses cleanly",
      },
    ];
  }

  return [
    {
      path,
      message: `the schema sends one of ${JSON.stringify(allowed)}; the mirror is ${describeZod(zod)}`,
    },
  ];
}

function compareArray(
  context: Context,
  zod: ZodTypeAny,
  node: JsonSchema,
  path: string,
): Mismatch[] {
  const mismatch = expectKind(zod, ZodFirstPartyTypeKind.ZodArray, node, path);
  if (mismatch.length > 0) return mismatch;
  const items = node.items;
  if (!items) return [];
  return compare(context, defOf(zod).type as ZodTypeAny, items, `${path}[]`);
}

function compareObject(
  context: Context,
  zod: ZodTypeAny,
  node: JsonSchema,
  path: string,
): Mismatch[] {
  const def = defOf(zod);

  // A free-form object (`dict[str, str]`, `dict[str, Any]`) is a record, not a shape.
  if (node.properties === undefined) {
    if (def.typeName !== ZodFirstPartyTypeKind.ZodRecord) {
      return [
        {
          path,
          message: `the schema sends a free-form object; the mirror is ${describeZod(zod)}`,
        },
      ];
    }
    const additional = node.additionalProperties;
    if (additional === undefined || additional === true) return [];
    if (additional === false) {
      return [{ path, message: "the schema sends an object with no properties at all" }];
    }
    return compare(context, def.valueType as ZodTypeAny, additional, `${path}[key]`);
  }

  if (def.typeName !== ZodFirstPartyTypeKind.ZodObject) {
    return [
      {
        path,
        message: `the schema sends an object; the mirror is ${describeZod(zod)}`,
      },
    ];
  }

  const shape = (def.shape as () => Record<string, ZodTypeAny>)();
  const properties = node.properties;
  const required = new Set(node.required ?? []);
  const mismatches: Mismatch[] = [];

  for (const key of Object.keys(properties)) {
    if (key in shape) continue;
    mismatches.push({
      path: `${path}.${key}`,
      message:
        "the schema sends this field; the mirror does not declare it, so `z.object` strips it and " +
        "the UI can never see it",
    });
  }

  for (const key of Object.keys(shape)) {
    if (key in properties) continue;
    mismatches.push({
      path: `${path}.${key}`,
      message: "the mirror declares this field; the schema has no such field",
    });
  }

  for (const [key, property] of Object.entries(properties)) {
    const mirrored = shape[key];
    if (!mirrored) continue;
    // A schema field with a default is still always serialised by FastAPI, so a mirror may
    // require it. A field the schema marks *required* being `.optional()` is the drift.
    if (required.has(key) && unwrapZod(mirrored).optional) {
      mismatches.push({
        path: `${path}.${key}`,
        message: "the schema always sends this field; the mirror marks it `.optional()`",
      });
    }
    mismatches.push(...compare(context, mirrored, property, `${path}.${key}`));
  }

  return mismatches;
}
