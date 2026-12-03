// Reading the committed OpenAPI document (phase-7 T20).
//
// The three things the contract check needs from the schema, and nothing else: resolve a `$ref`,
// find the operation a call site addresses, and find that operation's success-response schema.
// Pure — the document arrives as a parsed object; `lib/api/contract.test.ts` is what touches disk.
//
// **This module never encodes an endpoint, a field or a value.** Everything it knows comes from the
// document (Rule 4). A path or a shape that is not in `openapi.json` does not exist as far as the
// check is concerned, which is the property that makes the check worth trusting.

export type JsonSchema = {
  $ref?: string;
  type?: string | string[];
  anyOf?: JsonSchema[];
  items?: JsonSchema;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  additionalProperties?: boolean | JsonSchema;
  enum?: unknown[];
  const?: unknown;
  default?: unknown;
  title?: string;
  format?: string;
  description?: string;
};

export type Operation = {
  operationId?: string;
  parameters?: { name: string; in: string; required?: boolean }[];
  responses?: Record<string, { content?: Record<string, { schema?: JsonSchema }> }>;
};

export type OpenApiDocument = {
  openapi: string;
  paths: Record<string, Record<string, Operation>>;
  components?: { schemas?: Record<string, JsonSchema> };
};

// A path with every parameter erased, so a template literal from the client (`/orders/${id}`) and a
// route template from the server (`/orders/{order_number}`) become the same string. The two tiers
// name their parameters differently and always have; what has to agree is the shape.
export function normalisePath(path: string): string {
  return path.replace(/\{[^}]*\}/g, "{}");
}

export type ResolvedOperation = {
  /** The document's own path template, e.g. `/orders/{order_number}` — for readable failures. */
  path: string;
  method: string;
  operation: Operation;
};

/** The operation a `METHOD /path/{}` call site addresses, or null when the document has none. */
export function findOperation(
  doc: OpenApiDocument,
  method: string,
  normalisedPath: string,
): ResolvedOperation | null {
  const wanted = method.toLowerCase();
  for (const [path, methods] of Object.entries(doc.paths)) {
    if (normalisePath(path) !== normalisedPath) continue;
    const operation = methods[wanted];
    if (operation) return { path, method: wanted, operation };
  }
  return null;
}

/** Every path in the document that matches, whatever the method — for a "wrong verb" message. */
export function methodsFor(doc: OpenApiDocument, normalisedPath: string): string[] {
  const found: string[] = [];
  for (const [path, methods] of Object.entries(doc.paths)) {
    if (normalisePath(path) === normalisedPath) found.push(...Object.keys(methods));
  }
  return found.sort();
}

export type SuccessResponse =
  | { kind: "json"; status: string; schema: JsonSchema }
  | { kind: "empty"; status: string }
  | { kind: "missing" };

/**
 * The 2xx response an `apiFetch` call parses.
 *
 * A route declares exactly one success status (FastAPI derives it from `status_code`), so the
 * lowest 2xx is it. `kind: "empty"` is a 204 — a real contract, and the only place a `z.unknown()`
 * mirror is honest rather than a shrug.
 */
export function successResponse(operation: Operation): SuccessResponse {
  const statuses = Object.keys(operation.responses ?? {})
    .filter((code) => /^2\d\d$/.test(code))
    .sort();
  const status = statuses[0];
  if (status === undefined) return { kind: "missing" };

  const schema = operation.responses?.[status]?.content?.["application/json"]?.schema;
  return schema ? { kind: "json", status, schema } : { kind: "empty", status };
}

/** The response schema for a named status (`"409"`), for a `// contract:` directive that pins one. */
export function responseAtStatus(operation: Operation, status: string): SuccessResponse {
  const response = operation.responses?.[status];
  if (!response) return { kind: "missing" };
  const schema = response.content?.["application/json"]?.schema;
  return schema ? { kind: "json", status, schema } : { kind: "empty", status };
}

/** Declared query-parameter names for an operation. */
export function queryParameterNames(operation: Operation): Set<string> {
  return new Set(
    (operation.parameters ?? []).filter((p) => p.in === "query").map((p) => p.name),
  );
}

export class RefError extends Error {}

/**
 * Follow a `$ref` into `components.schemas`.
 *
 * Returns the component's name alongside its schema: the name is what the recursion guard in
 * `compare.ts` keys on, and what a failure message calls the shape (`ProductDetail.description`
 * rather than `#/components/schemas/ProductDetail/properties/description`).
 */
export function resolveRef(
  doc: OpenApiDocument,
  ref: string,
): { name: string; schema: JsonSchema } {
  const prefix = "#/components/schemas/";
  if (!ref.startsWith(prefix)) {
    throw new RefError(`unsupported $ref "${ref}" — only ${prefix}* is emitted by this API`);
  }
  const name = ref.slice(prefix.length);
  const schema = doc.components?.schemas?.[name];
  if (!schema) throw new RefError(`$ref "${ref}" names a schema the document does not define`);
  return { name, schema };
}
