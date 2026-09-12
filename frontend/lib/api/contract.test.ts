/// <reference types="vite/client" />
// The frontend↔backend wire contract (SPEC §14, §16; phase-7 T20).
//
// The 23 mirrors in this directory are hand-written copies of the Pydantic schemas, and for six
// phases nothing told one side when the other moved. That is not theoretical: the Phase-5 T15
// walkthrough found that adding a configured stole to the cart reported an error and bricked the
// cart page — a mirror that had drifted two phases earlier — and `OrderItemOut.artwork` shipped
// with a mirror that did not declare it, so nothing could render it.
//
// This test closes the class. It reads the committed `openapi.json` (kept fresh by
// `backend/tests/test_openapi_contract.py`), finds every place this directory turns a response body
// into a typed value, and compares the two shapes field by field. It hardcodes no endpoint and no
// field name: everything it checks comes from the document and from the source (Rule 4).
//
// When it goes red, the fix is on whichever side is wrong about the wire — and the message says
// which field, in which shape, at which call site.

import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { ZodTypeAny } from "zod";

import {
  collectCallSites,
  collectParseSites,
  type CallSite,
} from "../contract/callsites";
import { compareSchema, type Mismatch } from "../contract/compare";
import {
  findOperation,
  methodsFor,
  normalisePath,
  queryParameterNames,
  responseAtStatus,
  successResponse,
  type OpenApiDocument,
} from "../contract/openapi";

const API_DIR = join(__dirname);
const OPENAPI_PATH = join(__dirname, "..", "..", "..", "openapi.json");

// This test is the only thing that may go silently quiet: a scan that found nothing would pass
// every assertion below. The count is pinned so a refactor that moved the fetchers out of
// `lib/api/` has to come here and say so.
const EXPECTED_CALL_SITES = 104;

const doc: OpenApiDocument = JSON.parse(readFileSync(OPENAPI_PATH, "utf8")) as OpenApiDocument;

// Every module in this directory, so a mirror can be resolved from the name the call site wrote.
// A glob rather than a computed `import()`: the bundler can see it, and a missing module is a
// missing key here instead of a resolution error somewhere else.
const MODULES = import.meta.glob("./*.ts") as Record<string, () => Promise<unknown>>;

const sources = readdirSync(API_DIR)
  .filter((name) => name.endsWith(".ts") && !name.endsWith(".test.ts"))
  .sort()
  .map((name) => ({ name, text: readFileSync(join(API_DIR, name), "utf8") }));

const callSites = sources.flatMap(({ name, text }) => collectCallSites(name, text));

/** `file:line` — clickable, and the only thing a failure needs to be actionable. */
function where(site: CallSite): string {
  return `lib/api/${site.ref.file}:${site.ref.line}`;
}

function label(site: CallSite): string {
  return `${site.method} ${site.path} (${where(site)})`;
}

/**
 * The Zod object a call site passed, resolved through the module's own exports.
 *
 * `apiFetch(path, schema)` takes a bare exported identifier at every site but the three 204s, which
 * pass `z.unknown()`. Anything else is refused rather than guessed at — an expression the check
 * cannot resolve is a mirror it cannot verify, and quietly skipping one is how a gap like this
 * one starts.
 */
async function resolveSchema(site: CallSite): Promise<ZodTypeAny | "unknown"> {
  const expression = site.schemaExpression;
  if (expression === "z.unknown()") return "unknown";

  if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(expression)) {
    throw new Error(
      `${where(site)}: the schema argument is the expression \`${expression}\`. ` +
        "Give it a name and export it, so the contract check can resolve it.",
    );
  }

  const load = MODULES[`./${site.ref.file}`];
  if (!load) throw new Error(`${where(site)}: no module to import for ${site.ref.file}`);
  const module = (await load()) as Record<string, unknown>;
  const schema = module[expression];
  if (!schema) {
    throw new Error(
      `${where(site)}: \`${expression}\` is not exported from ${site.ref.file}. ` +
        "The contract check resolves mirrors through the module's exports.",
    );
  }
  return schema as ZodTypeAny;
}

describe("the OpenAPI contract", () => {
  it("finds every place lib/api parses a response body", () => {
    expect(
      callSites.length,
      "the call-site scan found a different number of sites than expected — if that is a real " +
        "refactor, update EXPECTED_CALL_SITES; if it is zero, the scan has broken",
    ).toBe(EXPECTED_CALL_SITES);
  });

  it("accounts for every Zod parse in lib/api", () => {
    const bare = sources
      .flatMap(({ name, text }) =>
        collectParseSites(name, text).map((site) => ({ ...site, file: name })),
      )
      .filter((site) => site.disposition === "bare");

    expect(
      bare.map((site) => `lib/api/${site.file}:${site.ref.line} — ${site.schemaExpression}`),
      "a response body is being parsed with nothing pinning it to a route. Add a " +
        "`// contract: <METHOD> <path> [<status>]` directive above it, or declare it out of scope " +
        "with `// contract: internal — <why>`.",
    ).toEqual([]);
  });

  it.each(callSites.map((site) => [label(site), site] as const))(
    "%s matches the schema",
    async (_name, site) => {
      const normalised = normalisePath(site.path);
      const resolved = findOperation(doc, site.method, normalised);

      if (!resolved) {
        const others = methodsFor(doc, normalised);
        throw new Error(
          others.length > 0
            ? `${where(site)}: the API has no ${site.method} for \`${site.path}\` — it answers ` +
              `${others.join(", ").toUpperCase()} there.`
            : `${where(site)}: the API has no route matching \`${site.path}\` at all.`,
        );
      }

      const response = site.status
        ? responseAtStatus(resolved.operation, site.status)
        : successResponse(resolved.operation);

      const schema = await resolveSchema(site);

      if (schema === "unknown") {
        // `z.unknown()` is not a shrug: it is only honest where there is no body to describe.
        expect(
          response.kind,
          `${where(site)}: the mirror is \`z.unknown()\`, but ${resolved.method.toUpperCase()} ` +
            `${resolved.path} returns a body. Mirror it.`,
        ).toBe("empty");
        return;
      }

      if (response.kind !== "json") {
        throw new Error(
          `${where(site)}: ${resolved.method.toUpperCase()} ${resolved.path} declares ` +
            `${response.kind === "empty" ? `${response.status} with no body` : "no 2xx response"}, ` +
            "but the call site parses one.",
        );
      }

      const mismatches: Mismatch[] = compareSchema(doc, schema, response.schema, "response");
      expect(mismatches.map(format), report(site, resolved.path, response.status)).toEqual([]);
    },
  );

  it.each(
    callSites
      .filter((site) => site.queryKeys !== null && site.queryKeys.length > 0)
      .map((site) => [label(site), site] as const),
  )("%s sends query parameters the route declares", (_name, site) => {
    const resolved = findOperation(doc, site.method, normalisePath(site.path));
    if (!resolved) return; // already failed, with a better message, in the test above
    const declared = queryParameterNames(resolved.operation);
    const undeclared = (site.queryKeys ?? []).filter((key) => !declared.has(key));
    expect(
      undeclared,
      `${where(site)}: ${resolved.method.toUpperCase()} ${resolved.path} declares no such query ` +
        `parameter. It accepts ${[...declared].sort().join(", ") || "none"}.`,
    ).toEqual([]);
  });
});

function format(mismatch: Mismatch): string {
  return `${mismatch.path}: ${mismatch.message}`;
}

function report(site: CallSite, path: string, status: string): string {
  return (
    `${where(site)} mirrors ${site.method} ${path} (${status}) and has drifted from it. ` +
    "Fix whichever side is wrong about the wire; if the backend moved, `make openapi` first."
  );
}
