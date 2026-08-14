"use client";

import { useQuery } from "@tanstack/react-query";

import { meQuery } from "../api/queries";

// The current session, resolved from the httpOnly cookie via GET /auth/me. A 401 (no/expired
// session) surfaces as `isError` with `me === null` — the guard treats that as unauthenticated
// rather than a hard failure. `csrfToken` (from the same query) is the single source every admin
// mutation reads, so it can never drift from the live session.
export function useAuth() {
  const query = useQuery(meQuery());
  const me = query.data ?? null;
  const isAuthenticated = me !== null && !me.is_guest && me.user_id !== null;
  const isAdmin = isAuthenticated && me.role === "admin";

  return {
    me,
    isAdmin,
    isPending: query.isPending,
    csrfToken: me?.csrf_token ?? null,
  };
}
