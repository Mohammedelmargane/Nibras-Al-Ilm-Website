import { toAbsolute } from "./urls";
import type { Availability, ProductDetail } from "../api/catalogue";
import { currencyCode } from "../config";
import { formatMoneyDecimal } from "../format/numerals";

// The §14 JSON-LD `Product` document. Pure: a product and an origin in, a plain object out, so the
// shape a crawler sees is asserted in `product-jsonld.test.ts` rather than pasted into a validator
// once and trusted forever.

const SCHEMA_AVAILABILITY = {
  in_stock: "https://schema.org/InStock",
  low_stock: "https://schema.org/LimitedAvailability",
  out_of_stock: "https://schema.org/OutOfStock",
} as const satisfies Record<Availability, string>;

export type ProductJsonLd = Record<string, unknown>;

/**
 * schema.org `Product` for one product page.
 *
 * **The offer is `base_price` and nothing else.** The storefront shows exactly that
 * (`ProductDetailView.tsx` — `priceHint: money(product.base_price)`) and no client code anywhere
 * adds `price_delta` to it. Summing base + delta to publish an `AggregateOffer` price range would
 * be introducing client-side price arithmetic that does not otherwise exist, for a rich snippet —
 * the wrong side of Rule 2. If a range is wanted later, the server computes it.
 *
 * `availability` is derived from the variants' §13 availability bands and is **omitted entirely**
 * when a product has no variants: there is no stock signal for such a product, and `InStock` is a
 * claim, not a default.
 */
export function buildProductJsonLd({
  product,
  base,
  url,
}: {
  product: ProductDetail;
  /** Site origin, for resolving image URLs. */
  base: string;
  /** Canonical absolute URL of the page this document is embedded in. */
  url: string;
}): ProductJsonLd {
  const offers: Record<string, unknown> = {
    "@type": "Offer",
    price: formatMoneyDecimal(product.base_price),
    priceCurrency: currencyCode,
    url,
  };

  const availability = aggregateAvailability(product.variants.map((v) => v.availability));
  if (availability) {
    offers.availability = availability;
  }

  const document: ProductJsonLd = {
    "@context": "https://schema.org",
    "@type": "Product",
    name: product.name,
    url,
    category: product.category.name,
    offers,
  };

  if (product.description) {
    document.description = product.description;
  }
  if (product.images.length > 0) {
    document.image = product.images.map((image) => toAbsolute(image.url, base));
  }
  // Variants are the SKU-bearing rows; a single-variant product has one real SKU worth publishing.
  // With several, the product itself has none and `sku` is left off rather than guessed at.
  if (product.variants.length === 1) {
    document.sku = product.variants[0].sku;
  }

  return document;
}

/** The strongest availability any variant offers, or `null` when there are no variants. */
function aggregateAvailability(bands: readonly Availability[]): string | null {
  if (bands.length === 0) return null;
  if (bands.includes("in_stock")) return SCHEMA_AVAILABILITY.in_stock;
  if (bands.includes("low_stock")) return SCHEMA_AVAILABILITY.low_stock;
  return SCHEMA_AVAILABILITY.out_of_stock;
}

/**
 * Serialise for embedding in a `<script type="application/ld+json">`.
 *
 * `<` is escaped to its `\u003c` JSON escape — a product named `</script><script>…` would
 * otherwise close the tag and execute, and product names are shop-controlled but arrive through an
 * admin form rather than a code review. `JSON.stringify` does not do this; React's `dangerouslySetInnerHTML`, by
 * definition, does not either. The escape is valid JSON and valid JSON-LD.
 */
export function serialiseJsonLd(document: ProductJsonLd): string {
  return JSON.stringify(document).replace(/</g, "\\u003c");
}
