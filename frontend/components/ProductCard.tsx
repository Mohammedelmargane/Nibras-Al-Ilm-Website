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

  return (
    <Link href={`/product/${product.slug}`} className="block rounded border p-4">
      {/* Plain <img>: catalogue images are absolute storage URLs; next/image domain config
          and optimisation are deferred to Phase 7 (§14). */}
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
