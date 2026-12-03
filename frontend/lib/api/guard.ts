import { notFound } from "next/navigation";

import { ApiError } from "./client";

// Runs a server-side fetch, translating a backend 404 (e.g. catalogue.product_not_found) into
// Next's not-found rendering. Other errors propagate. `notFound()` throws, so this never
// returns on a 404.
export async function fetchOrNotFound<T>(fn: () => Promise<T>): Promise<T> {
  try {
    return await fn();
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      notFound();
    }
    throw error;
  }
}
