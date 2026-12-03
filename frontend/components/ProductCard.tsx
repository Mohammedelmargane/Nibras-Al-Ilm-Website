import { Link } from "../i18n/navigation";
import { formatMoney, numeralSystemForLocale } from "../lib/format/numerals";
import type { ProductSummary } from "../lib/api/catalogue";
import type { Locale } from "../i18n/routing";

// A product card in a category listing. Price is a display-only hint (Rule 2 / Q5) formatted
// via the shared money utility — this component never touches the currency scale or Intl.
export function ProductCard({ product, locale }: { product: ProductSummary; locale: Locale }) {
  const image = product.images[0];
  const price = formatMoney(product.base_price, {
    locale,
    numeralSystem: numeralSystemForLocale(locale),
  });
  // A **configurable** stole is not bought from a product page — there is no variant to add and no
  // file to upload, only artwork that does not exist yet. Its card opens the guided steps (T43),
  // which is where that product is actually ordered; "Design your stole" in the header remains the
  // way into the full editor. Every other type keeps its product page.
  const href = product.type === "configurable" ? "/order-stole" : `/product/${product.slug}`;

  return (
    <Link href={href} className="block rounded border p-4">
      {/* Plain <img>: catalogue images are absolute storage URLs. This comment used to defer
          `next/image` to "Phase 7 (§14)" — wrong on both halves, and corrected at phase-7 T22
          rather than carried: §14 never asks for image optimisation, and Phase 7 is where this is
          now. It is a performance improvement with a named owner and trigger under BUILD_STATE
          "Known gaps", not a pointer at a phase that is already here. */}
      {image ? (
        <img
          src={image.url}
          alt={image.alt ?? product.name}
          className="mb-2 h-40 w-full object-cover"
        />
      ) : null}
      <h3 className="font-semibold">{product.name}</h3>
      <p className="mt-1">{price}</p>
    </Link>
  );
}
