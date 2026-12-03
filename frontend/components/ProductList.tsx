"use client";

import { useSuspenseQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { ProductCard } from "./ProductCard";
import { categoryProductsQuery } from "../lib/api/queries";
import type { Locale } from "../i18n/routing";

// The active products in a category (SPEC §3). Server-prefetched + hydrated.
export function ProductList({ slug }: { slug: string }) {
  const locale = useLocale() as Locale;
  const t = useTranslations("Category");
  const { data } = useSuspenseQuery(categoryProductsQuery(slug, locale));

  return (
    <section>
      <h1 className="mb-4 text-2xl font-bold">{data.category.name}</h1>
      {data.products.length === 0 ? (
        <p>{t("empty")}</p>
      ) : (
        <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {data.products.map((product) => (
            <li key={product.id}>
              <ProductCard product={product} locale={locale} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
