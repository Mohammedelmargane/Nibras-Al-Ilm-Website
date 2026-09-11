"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import type { CartItem } from "../../lib/api/cart";
import { formatNumber, numeralSystemForLocale } from "../../lib/format/numerals";
import type { Locale } from "../../i18n/routing";

// One priced cart line, of three shapes: a catalogue variant, a configured stole (a design line,
// which carries no variant identity at all), or a §7 class roster (a design line plus the set it is
// sold N times against). The quantity input is local UI state; committing it calls back to the
// parent's update mutation. Unit/line totals and the per-unit components come straight from the
// server (Rule 2) — nothing is computed here. Component labels resolve from message files keyed by
// the code suffix (Rule 4/5); an unmapped code degrades to the raw code rather than throwing.
//
// **Two component lists, shown apart, because §4 charges two different ways.** `components` are
// per-unit and sum to `unit_price`, so they are listed above it; `line_components` are §4's
// one-off charges — `setup_fee`, and `rush_fee` when the cart asked for rush — which sit outside
// the unit price and are added to the line once. Folding the second list into the first would
// charge a per-order fee once per stole, which on a sixty-name class roster is sixty rush fees.
//
// **A personalised line has no stepper, and that is a rule rather than a layout choice (phase-6
// Q5).** Its quantity *is* the roster's row count, derived server-side: sixty names at quantity two
// is either a hundred and twenty stoles or a bug, and nothing in the payload says which. So the
// line reads *"60 names"*, `PUT /cart/items/{id}` would answer `cart.quantity_derived` if it were
// ever called for one, and the way to order fewer stoles is to remove rows from the class table.
export function CartLineItem({
  item,
  money,
  disabled,
  onUpdate,
  onRemove,
}: {
  item: CartItem;
  money: (minor: number) => string;
  disabled: boolean;
  onUpdate: (itemId: string, quantity: number) => void;
  onRemove: (itemId: string) => void;
}) {
  const t = useTranslations("Cart");
  const tComponents = useTranslations("Cart.components");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const count = (value: number) => formatNumber(value, { locale, numeralSystem });
  // A configured stole has no SKU; what identifies it to the customer is how it will be printed.
  const tMethod = useTranslations("Configurator.method");
  const [quantity, setQuantity] = useState(String(item.quantity));

  // The line's secondary identity: a variant's SKU, or a design line's print method. Never the raw
  // `null` a design line carries in every variant field.
  const subtitle =
    item.variant_sku ?? (item.method && tMethod.has(item.method) ? tMethod(item.method) : null);
  const name = item.product_name ?? item.product_slug ?? "";

  const componentLabel = (code: string): string => {
    const key = code.replace("pricing.component.", "");
    return tComponents.has(key) ? tComponents(key) : code;
  };

  const parsed = Number(quantity);
  const canUpdate =
    Number.isInteger(parsed) && parsed >= 1 && parsed !== item.quantity && !disabled;

  // A §7 class line. Its quantity is printed, never counted here and never editable.
  const isPersonalized = item.personalization_set_id !== null;

  return (
    <li className="space-y-3 border-b py-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="font-semibold">{name}</p>
          {subtitle && <p className="text-sm text-gray-600">{subtitle}</p>}
        </div>
        <p className="font-semibold">{money(item.line_total)}</p>
      </div>

      <ul className="text-sm text-gray-600">
        {item.components.map((component) => (
          <li key={component.code} className="flex justify-between gap-4">
            <span>{componentLabel(component.code)}</span>
            <span>{money(component.amount)}</span>
          </li>
        ))}
        <li className="flex justify-between gap-4">
          <span>{t("unitPrice")}</span>
          <span>{money(item.unit_price)}</span>
        </li>
        {/* Below the unit price, and labelled as one-offs, because that is exactly what separates
            them: these are charged once for the line however many stoles it is. */}
        {item.line_components.map((component) => (
          <li key={component.code} className="flex justify-between gap-4">
            <span>{t("onceOff", { charge: componentLabel(component.code) })}</span>
            <span>{money(component.amount)}</span>
          </li>
        ))}
      </ul>

      <div className="flex items-center gap-3">
        {isPersonalized ? (
          <span className="text-sm">
            {t("names", { count: count(item.quantity) })}
          </span>
        ) : (
          <>
            <label className="flex items-center gap-2">
              <span className="text-sm">{t("quantity")}</span>
              <input
                type="number"
                min={1}
                step={1}
                value={quantity}
                disabled={disabled}
                onChange={(event) => setQuantity(event.target.value)}
                className="w-20 rounded border px-2 py-1"
                aria-label={`${t("quantity")} — ${subtitle ?? name}`}
              />
            </label>
            <button
              type="button"
              disabled={!canUpdate}
              onClick={() => onUpdate(item.id, parsed)}
              className="rounded border px-3 py-1 text-sm disabled:opacity-40"
            >
              {t("update")}
            </button>
          </>
        )}
        <button
          type="button"
          disabled={disabled}
          onClick={() => onRemove(item.id)}
          className="rounded border px-3 py-1 text-sm text-red-600 disabled:opacity-40"
        >
          {t("remove")}
        </button>
      </div>
    </li>
  );
}
