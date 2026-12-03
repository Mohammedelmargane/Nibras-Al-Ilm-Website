import {
  QueryClient,
  defaultShouldDehydrateQuery,
  isServer,
} from "@tanstack/react-query";

// Shared QueryClient factory (TanStack Query + Next App Router SSR pattern). Server-rendered
// pages prefetch into a per-request client and dehydrate it; the browser reuses a singleton so
// the hydrated cache survives client navigation. All server data flows through here
// (CONVENTIONS §4).
export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 60_000,
        refetchOnWindowFocus: false,
      },
      dehydrate: {
        // Include pending queries so streamed prefetches hydrate on the client too.
        shouldDehydrateQuery: (query) =>
          defaultShouldDehydrateQuery(query) || query.state.status === "pending",
      },
    },
  });
}

let browserQueryClient: QueryClient | undefined;

export function getQueryClient(): QueryClient {
  if (isServer) {
    // A fresh client per request — never shared across requests on the server.
    return makeQueryClient();
  }
  browserQueryClient ??= makeQueryClient();
  return browserQueryClient;
}
