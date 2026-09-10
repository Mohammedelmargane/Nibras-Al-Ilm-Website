import { z } from "zod";

import { ApiError, apiFetch } from "./client";

// Zod schemas mirroring the T4 auth contract (backend/app/schemas/auth.py). Session identity is
// carried by an httpOnly cookie (SPEC §13.7); the JSON body only echoes the account fields and
// the per-session CSRF token the client must replay on every state-changing request.

export const meResponseSchema = z.object({
  user_id: z.string().nullable(),
  email: z.string().nullable(),
  full_name: z.string().nullable(),
  role: z.string().nullable(),
  is_guest: z.boolean(),
  csrf_token: z.string(),
});

// A guest session carries no account — the backend echoes the per-session CSRF token (§13.7) and
// says so with `is_guest`, which is constant `true` here and is carried anyway: it is on the wire,
// and a mirror that omits a field makes it unreachable rather than absent (phase-7 T20).
export const guestResponseSchema = z.object({
  csrf_token: z.string(),
  is_guest: z.boolean(),
});

export const authResponseSchema = z.object({
  user_id: z.string(),
  email: z.string(),
  full_name: z.string(),
  role: z.string(),
  csrf_token: z.string(),
  is_guest: z.boolean(),
});

export type MeResponse = z.infer<typeof meResponseSchema>;
export type AuthResponse = z.infer<typeof authResponseSchema>;

// Header the backend reads the CSRF token from (settings.csrf_header_name, §13.7). A wire
// constant that must match the server default.
export const CSRF_HEADER = "X-CSRF-Token";

// A JSON mutation with the session's CSRF token replayed in that header (§13.7) — the shape every
// state-changing admin call takes. Lives here rather than in one caller because the concern is
// CSRF replay, which is this module's, and two admin API clients need it.
export function csrfJson(method: string, csrfToken: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify(body),
  };
}

// The current session. Throws ApiError(401) when there is no/expired session — callers treat
// that as "unauthenticated" rather than a hard error (see useAuth).
export function getMe(): Promise<MeResponse> {
  return apiFetch("/auth/me", meResponseSchema);
}

// Authenticate an account: sets the session cookie server-side and returns the CSRF token. The
// caller invalidates the ["me"] query so the new session (incl. csrf) becomes the single source.
export function login(email: string, password: string): Promise<AuthResponse> {
  return apiFetch("/auth/login", authResponseSchema, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
}

// Establish a guest session — a session without an account (backend decision Q4). Sets the
// httpOnly session cookie server-side and returns the CSRF token. No CSRF is required to call it.
export function createGuestSession(): Promise<z.infer<typeof guestResponseSchema>> {
  return apiFetch("/auth/guest", guestResponseSchema, { method: "POST" });
}

// The current storefront session, bootstrapping a guest one if none exists (§13 — guest carts). A
// registered user's own session is returned unchanged; only a 401 (no/expired session) triggers a
// guest create. This is the single place a storefront session comes into being; the cart needs a
// session (and its CSRF token) before any add/read/mutate.
export async function ensureSession(): Promise<MeResponse> {
  try {
    return await getMe();
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      await createGuestSession();
      return getMe();
    }
    throw error;
  }
}

// Destroy the current session (CSRF-protected, 204 — no body to validate).
export function logout(csrfToken: string): Promise<unknown> {
  return apiFetch("/auth/logout", z.unknown(), {
    method: "POST",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}
