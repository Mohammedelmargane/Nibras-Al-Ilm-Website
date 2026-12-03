import type { z, ZodTypeAny } from "zod";

// Base URL the browser uses to reach the FastAPI backend. Documented in frontend/.env.example
// as NEXT_PUBLIC_API_BASE_URL; falls back to the local dev API. Routes are mounted without an
// /api prefix (e.g. /catalogue/...).
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

// The backend reports failures as machine codes: HTTPException(detail={"code": "..."}).
// The client surfaces the code (not a sentence) so callers resolve it against message files
// (SPEC §12 — no user-facing literals in code). `code` is null when the body has no code.
//
// **`detail` is the rest of that object**, when the refusal carries more than its code. Some
// endpoints deliberately locate a failure so the person can act on it — the §7 class-list importer
// attaches the `row` and `column` where a file went wrong, because "row 34, column `name`" is what
// lets a representative fix their spreadsheet and "invalid file" sends them back to the shop
// (§13.1). Dropping it here would waste specificity the server went to trouble to produce. Null
// when the body has no structured detail; callers that only need the code ignore it.
//
// **`requestId` is the server's `X-Request-ID`** for the failed call (phase-7 T19). Every response
// carries one, `RequestContextMiddleware` binds it to every log line written while serving that
// request, and CORS is configured to expose the header — so a customer's "it broke" can be turned
// into the exact server-side log line instead of a search through a day's traffic. Null when the
// response carried no header (a network failure before the server answered, or an older API).
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | null,
    readonly detail: Record<string, unknown> | null = null,
    readonly requestId: string | null = null,
  ) {
    super(`API request failed (${status})${code ? `: ${code}` : ""}`);
    this.name = "ApiError";
  }
}

type DetailWithCode = { detail?: { code?: unknown } | null } | null;

export function extractCode(body: unknown): string | null {
  const detail = (body as DetailWithCode)?.detail;
  const code = detail && typeof detail === "object" ? (detail as { code?: unknown }).code : null;
  return typeof code === "string" ? code : null;
}

// The whole `detail` object, for the codes that carry more than one. Arrays are excluded as well
// as non-objects: FastAPI's own request-shape errors put a *list* in `detail`, which is not a
// keyed record and has no `code` either.
export function extractDetail(body: unknown): Record<string, unknown> | null {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (detail === null || typeof detail !== "object" || Array.isArray(detail)) return null;
  return detail as Record<string, unknown>;
}

// Typed fetch: sends the session cookie (SPEC §13.7 — httpOnly session), parses JSON, and
// validates the response against a Zod schema mirroring the Pydantic model (SPEC §1). A
// non-2xx response throws ApiError carrying the backend code.
export async function apiFetch<S extends ZodTypeAny>(
  path: string,
  schema: S,
  init?: RequestInit,
): Promise<z.output<S>> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    credentials: "include",
    ...init,
    headers: {
      Accept: "application/json",
      ...init?.headers,
    },
  });

  const body = await response.json().catch(() => null);

  if (!response.ok) {
    throw new ApiError(
      response.status,
      extractCode(body),
      extractDetail(body),
      response.headers.get("X-Request-ID"),
    );
  }

  // contract: internal — the generic machinery, not a call site. The schema belongs to the
  // caller, and `lib/api/contract.test.ts` checks it there against the route it was passed to.
  return schema.parse(body);
}

// Build a query string from defined params (drops undefined). Keeps callers declarative.
export function queryString(params: Record<string, string | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) {
      search.set(key, value);
    }
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}
