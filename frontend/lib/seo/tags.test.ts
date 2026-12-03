import { describe, expect, it } from "vitest";

import { CATALOGUE_REVALIDATE_SECONDS, catalogueTags, tagsForRevalidation } from "./tags";

// The tag vocabulary is the contract between `lib/api/catalogue`'s fetches and the revalidation
// webhook. Nothing else checks that the producer and the consumer agree, because they agree by
// construction here — which is exactly why the format itself is pinned.

describe("catalogueTags", () => {
  it("namespaces every tag so nothing collides with a future non-catalogue tag", () => {
    expect(catalogueTags.tree()).toBe("catalogue:tree");
    expect(catalogueTags.category("graduation")).toBe("catalogue:category:graduation");
    expect(catalogueTags.product("stole-classic")).toBe("catalogue:product:stole-classic");
  });
});

describe("tagsForRevalidation", () => {
  it("always drops the tree, because the sitemap is built from it", () => {
    expect(tagsForRevalidation({ products: [], categories: [] })).toEqual(["catalogue:tree"]);
  });

  it("maps slugs to their tags", () => {
    expect(tagsForRevalidation({ products: ["a", "b"], categories: ["graduation"] })).toEqual([
      "catalogue:tree",
      "catalogue:product:a",
      "catalogue:product:b",
      "catalogue:category:graduation",
    ]);
  });

  it("de-duplicates repeated slugs", () => {
    const tags = tagsForRevalidation({ products: ["a", "a"], categories: ["c", "c"] });
    expect(tags).toEqual(["catalogue:tree", "catalogue:product:a", "catalogue:category:c"]);
  });
});

describe("CATALOGUE_REVALIDATE_SECONDS", () => {
  it("is a bounded backstop, not 'never' or 'always'", () => {
    // A 0 would mean every crawler hit re-queries the API; a very large value would mean the
    // webhook is the only thing keeping the catalogue current, and it ships switched off.
    expect(CATALOGUE_REVALIDATE_SECONDS).toBeGreaterThan(0);
    expect(CATALOGUE_REVALIDATE_SECONDS).toBeLessThanOrEqual(24 * 3600);
  });
});
