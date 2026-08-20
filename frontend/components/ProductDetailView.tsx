"use client";

import { useSuspenseQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { AddToCartControl } from "./cart/AddToCartControl";
import { productQuery } from "../lib/api/queries";
import { formatMoney, formatNumber, numeralSystemForLocale } from "../lib/format/numerals";
import type { Locale } from "../i18n/routing";

export function ProductDetailView({ slug }: { slug: string }) {
  const locale = useLocale() as Locale;
  const t = useTranslations("Product");
  const { data: product } = useSuspenseQuery(productQuery(slug, locale));

  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minorUnits: number) => formatMoney(minorUnits, { locale, numeralSystem });
  const num = (value: number) => formatNumber(value, { locale, numeralSystem });

  return (
    <article className="space-y-6">
      <h1 className="text-2xl font-bold">{product.name}</h1>

      {product.images.length > 0 && (
        <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {product.images.map((image) => (
            <li key={image.id}>
              <img
                src={image.url}
                alt={image.alt ?? product.name}
                className="h-64 w-full object-cover"
              />
            </li>
          ))}
        </ul>
      )}

      {/* Display-only price hint — the server owns real pricing (Rule 2). */}
      <p className="text-xl">
        {t("priceHint")}: {money(product.base_price)}
      </p>

      {product.description && <p>{product.description}</p>}

      {/* Purchasable standard products (Q7) get an add-to-cart control; other types (upload,
          configurable) get their own flows in later phases. */}
      {product.type === "standard" && product.variants.length > 0 && (
        <AddToCartControl product={product} />
      )}

      {product.variants.length > 0 && (
        <section>
          <h2 className="mb-2 text-lg font-semibold">{t("variantsHeading")}</h2>
          <ul className="space-y-1">
            {product.variants.map((variant) => (
              <li key={variant.id} className="flex items-center justify-between gap-4">
                <span>{variant.sku}</span>
                <span>{t(`availability.${variant.availability}`)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {product.price_tiers.length > 0 && (
        <section>
          <h2 className="mb-2 text-lg font-semibold">{t("priceTiersHeading")}</h2>
          <table className="w-full text-start">
            <thead>
              <tr>
                <th className="text-start">{t("minQty")}</th>
                <th className="text-start">{t("maxQty")}</th>
                <th className="text-start">{t("unitPrice")}</th>
              </tr>
            </thead>
            <tbody>
              {product.price_tiers.map((tier) => (
                <tr key={tier.id}>
                  <td>{num(tier.min_qty)}</td>
                  <td>{tier.max_qty === null ? t("openEnded") : num(tier.max_qty)}</td>
                  <td>{money(tier.unit_price)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </article>
  );
}
