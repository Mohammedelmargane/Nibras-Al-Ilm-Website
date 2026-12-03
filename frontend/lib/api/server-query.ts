import { cache } from "react";

import { makeQueryClient } from "./query-client";

// Per-request QueryClient for server components. `cache()` memoises it within a single request
// so a page and its `generateMetadata` share one client (and one fetch per query). Imported
// only by server components — never by client code, so `cache` stays on the server.
export const getServerQueryClient = cache(makeQueryClient);
