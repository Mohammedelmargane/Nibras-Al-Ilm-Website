import { z } from "zod";

import { apiFetch } from "./client";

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

// Destroy the current session (CSRF-protected, 204 — no body to validate).
export function logout(csrfToken: string): Promise<unknown> {
  return apiFetch("/auth/logout", z.unknown(), {
    method: "POST",
    headers: { [CSRF_HEADER]: csrfToken },
  });
}
