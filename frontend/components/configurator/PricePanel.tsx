"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { designQuoteQuery } from "../../lib/api/queries";
import { useConfiguratorStore } from "../../lib/store/configurator";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { formatMoney, numeralSystemForLocale } from "../../lib/format/numerals";
import type { Locale } from "../../i18n/routing";

// The live itemised quote (SPEC §4 / §5.1). Every figure comes from `POST /pricing/quote` — the
// frontend holds no pricing formula (Rule 2). The query re-fetches whenever the stole, method, or
// design (`designRevision`) changes, so the price updates as colours are added (§15). The component
// labels reuse the shared `Cart.components` bag keyed by the code suffix (Rule 4/5).
export function PricePanel() {
  const t = useTranslations("Configurator.pricePanel");
  const tComponents = useTranslations("Cart.components");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("Configurator.errors");

  const stoleId = useConfiguratorStore((state) => state.selectedStoleId);
  const method = useConfiguratorStore((state) => state.selectedMethod);
  const revision = useConfiguratorStore((state) => state.designRevision);

  const quote = useQuery(
    designQuoteQuery({ stoleBaseId: stoleId, method, quantity: 1, revision }),
  );

  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minor: number) => formatMoney(minor, { locale, numeralSystem });
  const componentLabel = (code: string) => {
    const key = code.replace("pricing.component.", "");
    return tComponents.has(key) ? tComponents(key) : code;
  };

  if (stoleId === null || method === null) return null;

  const line = quote.data?.lines[0];

  return (
    <section aria-labelledby="price-heading" className="space-y-2">
      <h2 id="price-heading" className="text-sm font-medium">
        {t("title")}
      </h2>
      {quote.isPending ? (
        <p className="text-sm text-neutral-500">{t("loading")}</p>
      ) : quote.isError ? (
        <p role="alert" className="text-sm text-red-600">
          {errorMessage(quote.error)}
        </p>
      ) : (
        <div className="space-y-1 text-sm">
          <ul className="space-y-1">
            {line?.components.map((component) => (
              <li key={component.code} className="flex justify-between gap-4">
                <span>{componentLabel(component.code)}</span>
                <span>{money(component.amount)}</span>
              </li>
            ))}
          </ul>
          <div className="flex justify-between gap-4 border-t pt-1 font-medium">
            <span>{t("unitPrice")}</span>
            <span>{money(line?.unit_price ?? 0)}</span>
          </div>
          <div className="flex justify-between gap-4 font-semibold">
            <span>{t("total")}</span>
            <span>{money(quote.data.grand_total)}</span>
          </div>
        </div>
      )}
    </section>
  );
}
