// Finding, in the text of one `lib/api/*.ts` file, every place a response body is turned into a
// typed value (phase-7 T20).
//
// Pure: source text in, records out. `lib/api/contract.test.ts` resolves the schema expressions
// against the real modules and compares them with the OpenAPI document.
//
// Two kinds of site exist and both are found here, because a check that only saw one kind would go
// quietly blind the day someone wrote the other:
//
//  1. **`apiFetch(path, schema, init)`** — 95 of them, every one inside `lib/api/`. The path, the
//     method and the schema are all statically visible, so these need no annotation.
//  2. **A bespoke fetcher** that calls `schema.parse(...)` itself, because it needs a body
//     `apiFetch` would throw away (`checkout.ts` reads the §4 409 breakdown). These carry a
//     `// contract: <METHOD> <path> [<status>]` directive on the line above.
//
// Anything else that parses a body — a sub-shape of a deliberately untyped column, say — declares
// `// contract: internal — <reason>` and says why in the same breath. `collectParseSites` reports
// all three so the gate can insist every one of them is accounted for.

import ts from "typescript";

/** Where a finding is, for a failure message that can be clicked. */
export type SourceRef = { file: string; line: number };

export type CallSite = {
  ref: SourceRef;
  /** The client's own path, parameters erased: `/orders/{}/receipt`. */
  path: string;
  method: string;
  /**
   * The source text of the schema argument. Nearly always a bare identifier the gate looks up in
   * the module's exports; `z.unknown()` and `z.array(fontSchema)` are the four that are not.
   */
  schemaExpression: string;
  /**
   * Query keys the call site names literally, or null when it passes a pre-built string it built
   * elsewhere (three sites do). Null means "not statically visible", never "none".
   */
  queryKeys: string[] | null;
  /** Set by a `// contract:` directive that pins a non-default status, e.g. the 409. */
  status: string | null;
  origin: "apiFetch" | "directive";
};

export type ParseSite = {
  ref: SourceRef;
  /** The receiver of `.parse` / `.safeParse`, as written. */
  schemaExpression: string;
  /** `annotated` when a `// contract:` directive covers it, `internal` when it is declared out of
   *  scope with a reason, `bare` when nothing accounts for it. */
  disposition: "annotated" | "internal" | "bare";
  /** The reason text of a `contract: internal` declaration. */
  reason: string | null;
};

const DIRECTIVE = /^\s*(?:\/\/|\*)\s*contract:\s*(.+?)\s*$/;
const ROUTE_DIRECTIVE = /^([A-Z]+)\s+(\/\S*)(?:\s+(\d{3}))?$/;
const INTERNAL_DIRECTIVE = /^internal\b\s*(?:[—-]\s*(.*))?$/;

// The `RequestInit` helpers in `lib/api/*.ts`. Every one of them takes the HTTP method first
// (`csrfJson(method, csrfToken, body)`), which is what makes the method statically readable
// through a helper call. A new helper that broke that would be caught by `make contract`: its call
// sites would resolve to GET and fail to find their operation.
const INIT_HELPERS = new Set(["csrfJson", "jsonInit"]);

type Directive =
  | { kind: "route"; method: string; path: string; status: string | null }
  | { kind: "internal"; reason: string | null };

/** The `// contract:` directive attached to a node, if any. */
function directiveFor(node: ts.Node, source: ts.SourceFile): Directive | null {
  const text = source.getFullText();
  const ranges = ts.getLeadingCommentRanges(text, node.getFullStart()) ?? [];
  for (const range of ranges.slice().reverse()) {
    for (const line of text.slice(range.pos, range.end).split("\n")) {
      const match = DIRECTIVE.exec(line.replace(/^\s*\/\*+/, "").replace(/\*\/\s*$/, ""));
      if (!match) continue;
      const body = match[1];
      const route = ROUTE_DIRECTIVE.exec(body);
      if (route) {
        return { kind: "route", method: route[1], path: route[2], status: route[3] ?? null };
      }
      const internal = INTERNAL_DIRECTIVE.exec(body);
      if (internal) return { kind: "internal", reason: internal[1]?.trim() || null };
      throw new Error(
        `${source.fileName}: unreadable "contract:" directive — "${body}". ` +
          `Expected "contract: GET /path [200]" or "contract: internal — why".`,
      );
    }
  }
  return null;
}

/** The statement a call sits in, which is where a directive comment would be written. */
function annotatable(node: ts.Node): ts.Node {
  let current: ts.Node = node;
  while (current.parent && !ts.isStatement(current)) current = current.parent;
  return current;
}

function refFor(node: ts.Node, source: ts.SourceFile, file: string): SourceRef {
  return { file, line: source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1 };
}

function isCallTo(node: ts.Node, name: string): node is ts.CallExpression {
  return (
    ts.isCallExpression(node) &&
    ts.isIdentifier(node.expression) &&
    node.expression.text === name
  );
}

/**
 * The path a call site addresses, plus the query keys it names.
 *
 * A substitution is either the query string (a `queryString({…})` call, or a variable one was
 * built into) or a path parameter. Path parameters collapse to `{}` so the result can be compared
 * with a route template; the query string is lifted out, since it is not part of the path at all.
 */
export function readPath(
  expression: ts.Expression,
): { path: string; queryKeys: string[] | null } | null {
  if (ts.isStringLiteral(expression)) return { path: expression.text, queryKeys: [] };
  if (ts.isNoSubstitutionTemplateLiteral(expression)) {
    return { path: expression.text, queryKeys: [] };
  }
  if (!ts.isTemplateExpression(expression)) return null;

  let path = expression.head.text;
  let queryKeys: string[] | null = [];

  for (const span of expression.templateSpans) {
    const text = span.expression.getText();
    const isQuery = text.includes("queryString(") || /(^|\.)query$/.test(text);
    if (isQuery) {
      // A query string ends the path; the literal `?` some call sites write before it goes too.
      path = path.replace(/\?$/, "");
      const keys = queryKeysOf(span.expression);
      queryKeys = keys === null || queryKeys === null ? null : [...queryKeys, ...keys];
    } else {
      path += "{}";
    }
    path += span.literal.text;
  }

  return { path: path.replace(/\?$/, ""), queryKeys };
}

/** The keys of a `queryString({ a, b: c })` call — null when the argument is not a literal object. */
function queryKeysOf(expression: ts.Expression): string[] | null {
  if (!isCallTo(expression, "queryString")) return null;
  const argument = expression.arguments[0];
  if (!argument || !ts.isObjectLiteralExpression(argument)) return null;

  const keys: string[] = [];
  for (const property of argument.properties) {
    const name = property.name;
    if (!name) return null;
    if (ts.isIdentifier(name) || ts.isStringLiteral(name)) keys.push(name.text);
    else return null;
  }
  return keys;
}

/** The HTTP method of an `apiFetch` init argument: a literal `method`, a helper's first argument. */
export function readMethod(argument: ts.Expression | undefined): string | null {
  if (!argument) return "GET";

  if (ts.isObjectLiteralExpression(argument)) {
    for (const property of argument.properties) {
      if (!ts.isPropertyAssignment(property)) continue;
      const name = property.name;
      const named = (ts.isIdentifier(name) || ts.isStringLiteral(name)) && name.text === "method";
      if (!named) continue;
      return ts.isStringLiteral(property.initializer) ? property.initializer.text : null;
    }
    return "GET";
  }

  if (ts.isCallExpression(argument) && ts.isIdentifier(argument.expression)) {
    if (!INIT_HELPERS.has(argument.expression.text)) return null;
    const first = argument.arguments[0];
    return first && ts.isStringLiteral(first) ? first.text : null;
  }

  return null;
}

export function parseSource(file: string, text: string): ts.SourceFile {
  return ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
}

function walk(node: ts.Node, visit: (node: ts.Node) => void): void {
  visit(node);
  ts.forEachChild(node, (child) => walk(child, visit));
}

/** Every response body this file turns into a typed value. */
export function collectCallSites(file: string, text: string): CallSite[] {
  const source = parseSource(file, text);
  const sites: CallSite[] = [];

  walk(source, (node) => {
    if (isCallTo(node, "apiFetch")) {
      const [pathArgument, schemaArgument, initArgument] = node.arguments;
      const ref = refFor(node, source, file);
      const read = pathArgument ? readPath(pathArgument) : null;
      if (!read) {
        throw new Error(
          `${file}:${ref.line}: apiFetch path is not a literal the check can read ` +
            `("${pathArgument?.getText() ?? ""}"). Keep it a template literal.`,
        );
      }
      const method = readMethod(initArgument);
      if (method === null) {
        throw new Error(
          `${file}:${ref.line}: apiFetch method is not statically readable ` +
            `("${initArgument?.getText().replace(/\s+/g, " ") ?? ""}").`,
        );
      }
      sites.push({
        ref,
        path: read.path,
        method,
        schemaExpression: schemaArgument?.getText() ?? "",
        queryKeys: read.queryKeys,
        status: null,
        origin: "apiFetch",
      });
      return;
    }

    if (!isParseCall(node)) return;
    const directive = directiveFor(annotatable(node), source);
    if (directive?.kind !== "route") return;
    sites.push({
      ref: refFor(node, source, file),
      path: directive.path,
      method: directive.method,
      schemaExpression: (node.expression as ts.PropertyAccessExpression).expression.getText(),
      queryKeys: null,
      status: directive.status,
      origin: "directive",
    });
  });

  return sites;
}

function isParseCall(node: ts.Node): node is ts.CallExpression {
  return (
    ts.isCallExpression(node) &&
    ts.isPropertyAccessExpression(node.expression) &&
    (node.expression.name.text === "parse" || node.expression.name.text === "safeParse")
  );
}

/**
 * Every `.parse` / `.safeParse` in the file, with what accounts for it.
 *
 * The gate refuses a `bare` one. That is the rule that keeps the apiFetch scan honest: a new
 * bespoke fetcher cannot be added without either pinning it to a route or saying, in the source,
 * why it is not a wire contract.
 */
export function collectParseSites(file: string, text: string): ParseSite[] {
  const source = parseSource(file, text);
  const sites: ParseSite[] = [];

  walk(source, (node) => {
    if (!isParseCall(node)) return;
    const directive = directiveFor(annotatable(node), source);
    sites.push({
      ref: refFor(node, source, file),
      schemaExpression: (node.expression as ts.PropertyAccessExpression).expression.getText(),
      disposition:
        directive?.kind === "route"
          ? "annotated"
          : directive?.kind === "internal"
            ? "internal"
            : "bare",
      reason: directive?.kind === "internal" ? directive.reason : null,
    });
  });

  return sites;
}
