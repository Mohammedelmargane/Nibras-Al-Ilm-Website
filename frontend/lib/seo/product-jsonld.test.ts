import { describe, expect, it } from "vitest";

import { buildProductJsonLd, serialiseJsonLd } from "./product-jsonld";
import type { Availability, ProductDetail, PublicVariant } from "../api/catalogue";

const BASE = "https://nibras.ly";
const URL = `${BASE}/ar/product/stole-classic`;

function variant(sku: string, availability: Availability): PublicVariant {
  return { id: 1, sku, attributes: {}, price_delta: 5000, availability };
}

function product(overrides: Partial<ProductDetail> = {}): ProductDetail {
  return {
    id: 1,
    slug: "stole-classic",
    name: "وشاح تخرج كلاسيكي",
    description: "وشاح ساتان",
    type: "configurable_stole",
    base_price: 45500,
    is_active: true,
    meta_title: null,
    meta_description: null,
    category: { id: 2, slug: "graduation", name: "التخرج" },
    images: [{ id: 1, url: `${BASE}/media/products/1.jpg`, alt: "وشاح", sort_order: 0 }],
    variants: [],
    price_tiers: [],
    locale: "ar",
    ...overrides,
  };
}

describe("buildProductJsonLd", () => {
  it("is a schema.org Product with the fields a rich result needs", () => {
    const doc = buildProductJsonLd({ product: product(), base: BASE, url: URL });
    expect(doc["@context"]).toBe("https://schema.org");
    expect(doc["@type"]).toBe("Product");
    expect(doc.name).toBe("وشاح تخرج كلاسيكي");
    expect(doc.url).toBe(URL);
    expect(doc.category).toBe("التخرج");
    expect(doc.image).toEqual([`${BASE}/media/products/1.jpg`]);
  });

  // The money assertion. `45500` dirham is 45.5 LYD and must serialise as a plain decimal —
  // `formatMoney`'s grouping separators or a float artefact like 45.499999999999996 are both
  // prices Google rejects outright.
  it("prices the offer as a plain decimal in major units", () => {
    const offers = buildProductJsonLd({ product: product(), base: BASE, url: URL })
      .offers as Record<string, unknown>;
    expect(offers["@type"]).toBe("Offer");
    expect(offers.price).toBe("45.500");
    expect(offers.priceCurrency).toBe("LYD");
    expect(offers.url).toBe(URL);
  });

  // Rule 2's edge: the offer is `base_price` alone. Nothing on the client adds `price_delta`, and
  // this is not the place to start.
  it("ignores variant price deltas entirely", () => {
    const doc = buildProductJsonLd({
      product: product({ variants: [variant("SKU-1", "in_stock")] }),
      base: BASE,
      url: URL,
    });
    expect((doc.offers as Record<string, unknown>).price).toBe("45.500");
  });

  it("omits availability when there are no variants to derive it from", () => {
    const offers = buildProductJsonLd({ product: product(), base: BASE, url: URL })
      .offers as Record<string, unknown>;
    expect(offers).not.toHaveProperty("availability");
  });

  it("reports the strongest band any variant offers", () => {
    const cases: [Availability[], string][] = [
      [["out_of_stock", "in_stock"], "https://schema.org/InStock"],
      [["out_of_stock", "low_stock"], "https://schema.org/LimitedAvailability"],
      [["out_of_stock"], "https://schema.org/OutOfStock"],
    ];
    for (const [bands, expected] of cases) {
      const doc = buildProductJsonLd({
        product: product({ variants: bands.map((b, i) => variant(`SKU-${i}`, b)) }),
        base: BASE,
        url: URL,
      });
      expect((doc.offers as Record<string, unknown>).availability).toBe(expected);
    }
  });

  it("publishes a SKU only when exactly one variant owns it", () => {
    expect(buildProductJsonLd({ product: product(), base: BASE, url: URL })).not.toHaveProperty(
      "sku",
    );
    expect(
      buildProductJsonLd({
        product: product({ variants: [variant("SKU-1", "in_stock")] }),
        base: BASE,
        url: URL,
      }).sku,
    ).toBe("SKU-1");
    expect(
      buildProductJsonLd({
        product: product({
          variants: [variant("SKU-1", "in_stock"), variant("SKU-2", "in_stock")],
        }),
        base: BASE,
        url: URL,
      }),
    ).not.toHaveProperty("sku");
  });

  it("resolves a relative image URL against the site origin", () => {
    const doc = buildProductJsonLd({
      product: product({
        images: [{ id: 1, url: "/media/products/1.jpg", alt: null, sort_order: 0 }],
      }),
      base: BASE,
      url: URL,
    });
    expect(doc.image).toEqual([`${BASE}/media/products/1.jpg`]);
  });

  it("omits description and image rather than emitting empty ones", () => {
    const doc = buildProductJsonLd({
      product: product({ description: null, images: [] }),
      base: BASE,
      url: URL,
    });
    expect(doc).not.toHaveProperty("description");
    expect(doc).not.toHaveProperty("image");
  });
});

describe("serialiseJsonLd", () => {
  // The injection boundary. Product names come from an admin form, not a code review, and
  // `dangerouslySetInnerHTML` does no escaping of its own — a literal `</script>` in the payload
  // would close the tag and hand the rest of the string to the parser as markup.
  it("escapes < so a product name cannot close the script tag", () => {
    const serialised = serialiseJsonLd(
      buildProductJsonLd({
        product: product({ name: "</script><script>alert(1)</script>" }),
        base: BASE,
        url: URL,
      }),
    );
    expect(serialised).not.toContain("</script>");
    expect(serialised).not.toContain("<script>");
    expect(serialised).toContain("\\u003c");
    // Still valid JSON, and still the original name once parsed.
    expect(JSON.parse(serialised).name).toBe("</script><script>alert(1)</script>");
  });
});
