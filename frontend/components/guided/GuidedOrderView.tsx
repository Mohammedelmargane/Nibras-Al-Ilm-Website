"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { addCartDesignItem } from "../../lib/api/cart";
import { printMethodSchema, type PrintMethod } from "../../lib/api/configurator";
import { createDesignFromBrief, type GuidedSide } from "../../lib/api/guided";
import { createPersonalizationSet } from "../../lib/api/personalization";
import {
  configQuery,
  fontsQuery,
  sessionQuery,
  stolesQuery,
  vinylColorsQuery,
} from "../../lib/api/queries";
import { formatMoney, numeralSystemForLocale } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useRouter } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";

// Ordering a stole by answering questions (T43) — the stepped alternative to `/configure`.
//
// **Every choice is a shop row.** The cuts, the colours each cut is sold in, which print methods a
// colour allows, the vinyl palette and its stock, the fonts and the colour cap all come from the
// configurator endpoints (Rule 4): a stole added in the admin appears here with no deploy, and a
// combination the shop does not sell cannot be picked.
//
// **The server does the layout.** This screen sends the customer's *answers* — never coordinates or
// sizes — and `POST /designs/from-brief` places the text on the stole's panels and returns an
// ordinary design (`services/guided`). That is what lets the last step use the same cart, the same
// §4 prices, the same §7 class list and the same §8 proof gate as a design drawn in the editor.
//
// Money shown is the stole's listed price, a display hint (Rule 2): the cart re-prices the design.
// All strings from message files (§12); logical Tailwind only (Rule 5).

type Step = "style" | "colour" | "method" | "sides" | "quantity" | "review";

const STEPS: Step[] = ["style", "colour", "method", "sides", "quantity", "review"];

// The two §5.1 methods, taken from the schema that already declares them rather than re-listed here
// — which method a *colour* allows is shop data (Rule 4) and is filtered from the row below.
const METHODS = printMethodSchema.options;

/** What the customer has typed for one side, before it becomes a `GuidedSide`. */
type SideDraft = { text: string; font: string; fill: string };

const BLANK_SIDE: SideDraft = { text: "", font: "", fill: "" };

export function GuidedOrderView() {
  const locale = useLocale() as Locale;
  const t = useTranslations("GuidedOrder");
  const tCommon = useTranslations("Common");
  const tMethod = useTranslations("Configurator.method");
  const errorMessage = useApiErrorMessage("GuidedOrder.errors");
  const router = useRouter();

  const money = (minor: number) =>
    formatMoney(minor, { locale, numeralSystem: numeralSystemForLocale(locale) });

  const session = useQuery(sessionQuery());
  const csrfToken = session.data?.csrf_token ?? null;
  const stoles = useQuery(stolesQuery(locale));
  const vinyl = useQuery(vinylColorsQuery(locale));
  const fonts = useQuery(fontsQuery());
  const config = useQuery(configQuery(locale));

  const [step, setStep] = useState<Step>("style");
  const [styleId, setStyleId] = useState<number | null>(null);
  const [colourId, setColourId] = useState<number | null>(null);
  const [method, setMethod] = useState<PrintMethod | null>(null);
  const [sides, setSides] = useState<Record<number, SideDraft>>({});
  const [nameSide, setNameSide] = useState<number | null>(null);
  const [perGraduate, setPerGraduate] = useState(false);
  const [quantity, setQuantity] = useState(1);
  const [note, setNote] = useState("");

  const style = stoles.data?.styles.find((s) => s.id === styleId) ?? null;
  const panels = style?.panels ?? [];
  const pairs = stoles.data?.stoles ?? [];
  // The colours this cut is actually sold in — the matrix, not every colour the shop owns.
  const colours = (stoles.data?.colours ?? []).filter((colour) =>
    pairs.some((pair) => pair.style_id === styleId && pair.colour_id === colour.id),
  );
  const colour = colours.find((c) => c.id === colourId) ?? null;
  const pair = pairs.find((p) => p.style_id === styleId && p.colour_id === colourId) ?? null;
  const methods = METHODS.filter((option) => colour?.allowed_methods.includes(option));
  const inStockVinyl = (vinyl.data?.colors ?? []).filter((c) => c.stock_length_mm > 0);
  const fontList = fonts.data ?? [];

  const sideOf = (index: number): SideDraft => sides[index] ?? BLANK_SIDE;
  const filled = panels
    .map((_, index) => index)
    .filter((index) => sideOf(index).text.trim() !== "");
  const distinctColours = new Set(filled.map((index) => sideOf(index).fill)).size;
  const colourCap = config.data?.max_vinyl_colors ?? 4;
  const overColourCap = method === "vinyl" && distinctColours > colourCap;

  const setSide = (index: number, patch: Partial<SideDraft>) =>
    setSides((current) => ({ ...current, [index]: { ...sideOf(index), ...patch } }));

  const place = useMutation({
    mutationFn: async () => {
      if (pair === null || method === null) throw new Error("no stole chosen");
      const payload: GuidedSide[] = filled.map((index) => ({
        panel_index: index,
        text: sideOf(index).text.trim(),
        font_family: sideOf(index).font,
        fill: sideOf(index).fill,
        personalise: perGraduate && nameSide === index,
      }));
      const design = await createDesignFromBrief(
        {
          stole_base_id: pair.id,
          method,
          sides: payload,
          note: note.trim() || undefined,
        },
        csrfToken ?? "",
      );
      // A class order opens the existing §7 roster against this design and continues there; an
      // ordinary one becomes a cart line at the quantity chosen.
      if (perGraduate) {
        const set = await createPersonalizationSet(design.id, csrfToken ?? "");
        return `/configure/class/${set.id}` as const;
      }
      await addCartDesignItem(design.id, quantity, csrfToken ?? "", locale);
      return "/cart" as const;
    },
    onSuccess: (destination) => router.push(destination),
  });

  if (stoles.isPending || vinyl.isPending || fonts.isPending || config.isPending) {
    return <p>{tCommon("loading")}</p>;
  }
  if (stoles.isError) {
    return (
      <p className="text-red-600" role="alert">
        {errorMessage(stoles.error)}
      </p>
    );
  }

  // What each step needs before it can be left. The review step's own button places the order.
  const canContinue: Record<Step, boolean> = {
    style: styleId !== null,
    colour: colourId !== null && pair !== null,
    method: method !== null,
    sides:
      filled.length > 0 &&
      !overColourCap &&
      filled.every((index) => sideOf(index).font !== "" && sideOf(index).fill !== ""),
    quantity: perGraduate ? nameSide !== null && filled.includes(nameSide) : quantity >= 1,
    review: true,
  };

  const index = STEPS.indexOf(step);
  const go = (delta: number) => {
    const next = STEPS[index + delta];
    if (next) setStep(next);
  };

  const heading = <h2 className="mb-3 text-lg font-semibold">{t(`steps.${step}`)}</h2>;
  const choice = "flex w-full items-center justify-between gap-4 rounded border px-4 py-3 text-start";

  return (
    <section className="space-y-6">
      <ol className="flex flex-wrap gap-2 text-sm text-gray-600">
        {STEPS.map((name, position) => (
          <li
            key={name}
            aria-current={name === step ? "step" : undefined}
            className={`rounded px-2 py-1 ${name === step ? "bg-gray-900 text-white" : "bg-gray-100"}`}
          >
            {position + 1}. {t(`steps.${name}`)}
          </li>
        ))}
      </ol>

      {step === "style" && (
        <div>
          {heading}
          <ul className="space-y-2">
            {(stoles.data?.styles ?? []).map((option) => (
              <li key={option.id}>
                <button
                  type="button"
                  className={`${choice} ${option.id === styleId ? "border-gray-900" : ""}`}
                  onClick={() => {
                    setStyleId(option.id);
                    setColourId(null);
                    setMethod(null);
                    setSides({});
                    setNameSide(null);
                  }}
                >
                  <span>{option.name}</span>
                  <span className="text-sm text-gray-600">
                    {t("sideCount", { count: option.panels.length })}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {step === "colour" && (
        <div>
          {heading}
          <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            {colours.map((option) => {
              const priced = pairs.find((p) => p.style_id === styleId && p.colour_id === option.id);
              return (
                <li key={option.id}>
                  <button
                    type="button"
                    className={`${choice} ${option.id === colourId ? "border-gray-900" : ""}`}
                    onClick={() => {
                      setColourId(option.id);
                      setMethod(null);
                    }}
                  >
                    <span className="flex items-center gap-2">
                      <span
                        aria-hidden="true"
                        className="inline-block h-5 w-5 rounded-full border"
                        style={{ backgroundColor: option.hex }}
                      />
                      {option.name}
                    </span>
                    {priced && <span className="text-sm">{money(priced.base_price)}</span>}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {step === "method" && (
        <div>
          {heading}
          <ul className="space-y-2">
            {methods.map((option) => (
              <li key={option}>
                <button
                  type="button"
                  className={`${choice} ${option === method ? "border-gray-900" : ""}`}
                  onClick={() => setMethod(option)}
                >
                  <span>{tMethod(option)}</span>
                  <span className="text-sm text-gray-600">{t(`methodHint.${option}`)}</span>
                </button>
              </li>
            ))}
          </ul>
          {methods.length === 0 && <p>{t("noMethods")}</p>}
        </div>
      )}

      {step === "sides" && (
        <div className="space-y-4">
          {heading}
          <p className="max-w-prose text-sm text-gray-600">{t("sidesHint")}</p>
          {panels.map((panel, panelIndex) => (
            <fieldset key={panelIndex} className="space-y-3 rounded border p-4">
              <legend className="text-sm font-semibold">
                {t(`panelRole.${panel.role}`)} ({panel.print_area_width_mm} ×{" "}
                {panel.print_area_height_mm} mm)
              </legend>
              <label className="block">
                <span className="mb-1 block text-sm">{t("sideText")}</span>
                <input
                  value={sideOf(panelIndex).text}
                  onChange={(event) => setSide(panelIndex, { text: event.target.value })}
                  className="w-full rounded border px-3 py-2"
                />
              </label>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="mb-1 block text-sm">{t("sideFont")}</span>
                  <select
                    value={sideOf(panelIndex).font}
                    onChange={(event) => setSide(panelIndex, { font: event.target.value })}
                    className="w-full rounded border px-3 py-2"
                  >
                    <option value="">{t("chooseFont")}</option>
                    {fontList.map((font) => (
                      <option key={font.id} value={font.family_name}>
                        {font.family_name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block">
                  <span className="mb-1 block text-sm">{t("sideColour")}</span>
                  {method === "vinyl" ? (
                    <select
                      value={sideOf(panelIndex).fill}
                      onChange={(event) => setSide(panelIndex, { fill: event.target.value })}
                      className="w-full rounded border px-3 py-2"
                    >
                      <option value="">{t("chooseColour")}</option>
                      {inStockVinyl.map((swatch) => (
                        <option key={swatch.id} value={swatch.hex}>
                          {swatch.name}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      type="color"
                      value={sideOf(panelIndex).fill || "#ffffff"}
                      onChange={(event) => setSide(panelIndex, { fill: event.target.value })}
                      className="h-10 w-full rounded border"
                    />
                  )}
                </label>
              </div>
            </fieldset>
          ))}
          {/* §5.1: every distinct vinyl colour is another press pass, and the shop caps them. */}
          {method === "vinyl" && (
            <p className={overColourCap ? "text-sm text-red-600" : "text-sm text-gray-600"}>
              {t("colourCount", { count: distinctColours, max: colourCap })}
            </p>
          )}
          <label className="block">
            <span className="mb-1 block text-sm">{t("note")}</span>
            <textarea
              value={note}
              rows={2}
              onChange={(event) => setNote(event.target.value)}
              className="w-full rounded border px-3 py-2"
            />
          </label>
        </div>
      )}

      {step === "quantity" && (
        <div className="space-y-4">
          {heading}
          <ul className="space-y-2">
            <li>
              <label className={choice}>
                <span>
                  <span className="block">{t("sameText")}</span>
                  <span className="block text-sm text-gray-600">{t("sameTextHint")}</span>
                </span>
                <input
                  type="radio"
                  name="quantity-mode"
                  checked={!perGraduate}
                  onChange={() => setPerGraduate(false)}
                />
              </label>
            </li>
            <li>
              <label className={choice}>
                <span>
                  <span className="block">{t("perGraduate")}</span>
                  <span className="block text-sm text-gray-600">{t("perGraduateHint")}</span>
                </span>
                <input
                  type="radio"
                  name="quantity-mode"
                  checked={perGraduate}
                  onChange={() => setPerGraduate(true)}
                />
              </label>
            </li>
          </ul>

          {perGraduate ? (
            <label className="block">
              <span className="mb-1 block text-sm">{t("nameSide")}</span>
              <select
                value={nameSide ?? ""}
                onChange={(event) => setNameSide(Number(event.target.value))}
                className="w-full rounded border px-3 py-2"
              >
                <option value="">{t("chooseSide")}</option>
                {filled.map((panelIndex) => (
                  <option key={panelIndex} value={panelIndex}>
                    {t(`panelRole.${panels[panelIndex]?.role ?? ""}`)} — {sideOf(panelIndex).text}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <label className="block">
              <span className="mb-1 block text-sm">{t("quantity")}</span>
              <input
                type="number"
                min="1"
                value={quantity}
                onChange={(event) => setQuantity(Math.max(1, Number(event.target.value)))}
                className="w-32 rounded border px-3 py-2"
              />
            </label>
          )}
        </div>
      )}

      {step === "review" && (
        <div className="space-y-4">
          {heading}
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between gap-4">
              <dt className="text-gray-600">{t("steps.style")}</dt>
              <dd>{style?.name}</dd>
            </div>
            <div className="flex justify-between gap-4">
              <dt className="text-gray-600">{t("steps.colour")}</dt>
              <dd>{colour?.name}</dd>
            </div>
            <div className="flex justify-between gap-4">
              <dt className="text-gray-600">{t("steps.method")}</dt>
              <dd>{method ? tMethod(method) : ""}</dd>
            </div>
            {filled.map((panelIndex) => (
              <div key={panelIndex} className="flex justify-between gap-4">
                <dt className="text-gray-600">
                  {t(`panelRole.${panels[panelIndex]?.role ?? ""}`)}
                </dt>
                <dd>{sideOf(panelIndex).text}</dd>
              </div>
            ))}
            <div className="flex justify-between gap-4">
              <dt className="text-gray-600">{t("steps.quantity")}</dt>
              <dd>{perGraduate ? t("perGraduate") : quantity}</dd>
            </div>
            {pair && (
              <div className="flex justify-between gap-4 border-t pt-2">
                <dt className="text-gray-600">{t("fromPrice")}</dt>
                <dd>{money(pair.base_price)}</dd>
              </div>
            )}
          </dl>
          <p className="max-w-prose text-sm text-gray-600">{t("whatHappensNext")}</p>
          <button
            type="button"
            onClick={() => place.mutate()}
            disabled={csrfToken === null || place.isPending}
            className="rounded bg-black px-6 py-3 text-white disabled:opacity-40"
          >
            {place.isPending ? t("placing") : perGraduate ? t("continueToNames") : t("addToCart")}
          </button>
          {place.isError && (
            <p className="text-red-600" role="alert">
              {errorMessage(place.error)}
            </p>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {index > 0 && (
          <button type="button" onClick={() => go(-1)} className="rounded border px-4 py-2">
            {t("back")}
          </button>
        )}
        {step !== "review" && (
          <button
            type="button"
            onClick={() => go(1)}
            disabled={!canContinue[step]}
            className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
          >
            {t("next")}
          </button>
        )}
      </div>
    </section>
  );
}
