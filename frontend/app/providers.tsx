"use client";

import { QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { getQueryClient } from "../lib/api/query-client";

// All server data (catalogue, inventory, pricing quotes) flows through TanStack Query —
// never duplicated into other client stores (CONVENTIONS §4). `getQueryClient()` returns the
// browser singleton here, so a server-prefetched + hydrated cache is reused across navigation.
export function Providers({ children }: { children: ReactNode }) {
  const queryClient = getQueryClient();

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}
