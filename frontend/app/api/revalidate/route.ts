import { timingSafeEqual } from "node:crypto";
import { revalidateTag } from "next/cache";
import { NextResponse } from "next/server";
import { z } from "zod";

import { tagsForRevalidation } from "../../../lib/seo/tags";

// The §14 cache-invalidation webhook: the API calls this after an admin catalogue write so a price
// or a product name is live immediately instead of at the end of the hour-long backstop.
//
// **Server-to-server, and it has to be.** The obvious design — the admin browser calling this
// after a successful save — cannot be authenticated at all: the session cookie is host-only on the
// API origin (there is no cookie `Domain` anywhere in `backend/app/core/config.py`), so a Next
// server on the site host never receives it, and the endpoint would be open to any visitor as a
// cache-churn lever. The API holds a shared secret instead and calls this directly.
//
// `REVALIDATE_SECRET` is deliberately **not** a `NEXT_PUBLIC_` var — that prefix inlines a value
// into the browser bundle, which for a secret is the whole failure. It is read at runtime, so
// setting it needs a restart, not a rebuild.
//
// Excluded from next-intl's middleware by the existing `api` matcher exclusion (`middleware.ts`),
// so it is reachable unprefixed at `/api/revalidate`.

// `node:crypto`'s constant-time compare needs the Node runtime, not the edge one.
export const runtime = "nodejs";

/** The webhook body. Slugs, never tags — the tag vocabulary is this tier's alone (`lib/seo/tags`). */
const revalidationRequestSchema = z.object({
  products: z.array(z.string().min(1)).default([]),
  categories: z.array(z.string().min(1)).default([]),
});

function authorised(presented: string | null): boolean {
  const secret = process.env.REVALIDATE_SECRET ?? "";
  if (secret === "" || presented === null) return false;
  const a = Buffer.from(presented);
  const b = Buffer.from(secret);
  // `timingSafeEqual` throws on a length mismatch, so the lengths are compared first. That leaks
  // the secret's length and nothing else, which is the standard trade and the reason the check is
  // written out rather than left to a `===`.
  return a.length === b.length && timingSafeEqual(a, b);
}

export async function POST(request: Request) {
  if ((process.env.REVALIDATE_SECRET ?? "") === "") {
    // Off is the shipped default. Say so out loud: a 404 or a silent 200 here is exactly how an
    // operator ends up believing invalidation works when nothing is listening.
    console.warn("revalidate: refused, REVALIDATE_SECRET is not set");
    return NextResponse.json({ code: "revalidate.disabled" }, { status: 503 });
  }
  if (!authorised(request.headers.get("x-revalidate-secret"))) {
    return NextResponse.json({ code: "revalidate.unauthorized" }, { status: 401 });
  }

  const parsed = revalidationRequestSchema.safeParse(await request.json().catch(() => null));
  if (!parsed.success) {
    return NextResponse.json({ code: "revalidate.invalid_payload" }, { status: 422 });
  }

  const tags = tagsForRevalidation(parsed.data);
  for (const tag of tags) {
    revalidateTag(tag);
  }
  return NextResponse.json({ revalidated: tags });
}
