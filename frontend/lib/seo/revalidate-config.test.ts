import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { CATALOGUE_REVALIDATE_SECONDS } from "./tags";

// Next statically analyses a route's `export const revalidate` at build time and **rejects an
// imported identifier** — `next build` fails with "Unknown identifier CATALOGUE_REVALIDATE_SECONDS
// at revalidate". So each catalogue route writes the number out, and the one place the number is
// decided (`lib/seo/tags.ts`) can no longer be the only place it appears.
//
// This closes that: the same duplication the build forces, checked instead of trusted. Change the
// constant alone and these fail by name, rather than four routes quietly keeping the old window.

const ROOT = join(__dirname, "..", "..");

const CATALOGUE_ROUTES = [
  "app/sitemap.ts",
  "app/[locale]/(shop)/page.tsx",
  "app/[locale]/(shop)/category/[slug]/page.tsx",
  "app/[locale]/(shop)/product/[slug]/page.tsx",
];

describe("catalogue route revalidate windows", () => {
  it.each(CATALOGUE_ROUTES)("%s declares the shared window as a literal", (route) => {
    const source = readFileSync(join(ROOT, route), "utf8");
    const match = source.match(/^export const revalidate = (\d+);$/m);
    expect(match, `${route} declares no literal \`export const revalidate\``).not.toBeNull();
    expect(Number(match![1])).toBe(CATALOGUE_REVALIDATE_SECONDS);
  });

  // The catalogue pages must not opt out of caching: `force-dynamic` silently makes `revalidate`
  // dead code, and §14's "statically cacheable" would be a comment rather than a behaviour.
  it.each(CATALOGUE_ROUTES)("%s does not force dynamic rendering", (route) => {
    const source = readFileSync(join(ROOT, route), "utf8");
    expect(source).not.toMatch(/^export const dynamic = /m);
  });

  // Next caches a dynamic segment's renders **only if the segment declares
  // `generateStaticParams`** — even when the function returns nothing. Delete it as dead code and
  // both pages silently go back to `Cache-Control: no-store`, with their `revalidate` still sitting
  // there looking correct. Measured, not assumed: that is the state these two routes were in until
  // the empty declaration was added (phase-7 T22).
  it.each([
    "app/[locale]/(shop)/category/[slug]/page.tsx",
    "app/[locale]/(shop)/product/[slug]/page.tsx",
  ])("%s declares generateStaticParams, without which it is not cached at all", (route) => {
    const source = readFileSync(join(ROOT, route), "utf8");
    expect(source).toMatch(/export async function generateStaticParams\(\)/);
  });
});
