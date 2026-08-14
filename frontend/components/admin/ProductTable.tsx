"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { adminProductsQuery } from "../../lib/api/queries";
import { formatMoney, numeralSystemForLocale } from "../../lib/format/numerals";
import { Link } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";

// The admin product list (SPEC §11) — every product, active and inactive (the storefront view
// hides inactive ones). Bilingual passthrough, so the displayed name is picked by the active UI
// locale. Prices are display-only hints via the shared formatter (Rule 2). Logical props only.
export function ProductTable() {
  const locale = useLocale() as Locale;
  const t = useTranslations("Admin");
  const { data, isPending, isError } = useQuery(adminProductsQuery());

  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minorUnits: number) => formatMoney(minorUnits, { locale, numeralSystem });

  if (isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }
  if (isError) {
    return <p className="p-6 text-red-600">{t("errors.generic")}</p>;
  }

  return (
    <main className="p-6">
      <div className="mb-4 flex items-center justify-between">
        <h1 className="text-2xl font-bold">{t("productsTitle")}</h1>
        <Link href="/admin/products/new" className="rounded bg-black px-3 py-2 text-white">
          {t("newProduct")}
        </Link>
      </div>

      {data.length === 0 ? (
        <p>{t("noProducts")}</p>
      ) : (
        <table className="w-full text-start">
          <thead>
            <tr className="border-b">
              <th className="py-2 text-start">{t("nameLabel")}</th>
              <th className="py-2 text-start">{t("typeLabel")}</th>
              <th className="py-2 text-start">{t("priceLabel")}</th>
              <th className="py-2 text-start">{t("statusLabel")}</th>
              <th className="py-2 text-start">{t("actionsLabel")}</th>
            </tr>
          </thead>
          <tbody>
            {data.map((product) => (
              <tr key={product.id} className="border-b">
                <td className="py-2">{locale === "ar" ? product.name_ar : product.name_en}</td>
                <td className="py-2">{t(`type.${product.type}`)}</td>
                <td className="py-2">{money(product.base_price)}</td>
                <td className="py-2">
                  {product.is_active ? t("active") : t("inactive")}
                </td>
                <td className="py-2">
                  <Link href={`/admin/products/${product.id}`} className="underline">
                    {t("edit")}
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}
