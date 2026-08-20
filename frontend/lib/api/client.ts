import type { z, ZodTypeAny } from "zod";

// Base URL the browser uses to reach the FastAPI backend. Documented in frontend/.env.example
// as NEXT_PUBLIC_API_BASE_URL; falls back to the local dev API. Routes are mounted without an
// /api prefix (e.g. /catalogue/...).
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

// The backend reports failures as machine codes: HTTPException(detail={"code": "..."}).
// The client surfaces the code (not a sentence) so callers resolve it against message files
// (SPEC §12 — no user-facing literals in code). `code` is null when the body has no code.
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | null,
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
    throw new ApiError(response.status, extractCode(body));
  }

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
