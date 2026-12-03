"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { fontsQuery } from "../../lib/api/queries";
import { isArabic } from "../../lib/arabic";
import { MAX_CURVATURE } from "../../lib/canvas/curve";
import { isFieldKey } from "../../lib/canvas/fields";
import { newObjectFill } from "../../lib/configurator/fill";
import { useConfiguratorStore } from "../../lib/store/configurator";
import { useCanvasController } from "./CanvasControllerContext";

// The text tool (SPEC §5.7 / §5.8). Adds/edits a text object through the imperative canvas
// controller (Rule 6 — event handlers, never a store→Fabric effect). The §5.8 Arabic constraints
// are enforced here in the UI **and** on the canvas **and** by the T5 validator: when the active
// text is Arabic the letter-spacing control is hidden (item 2), justify is disabled (item 3), and
// the curve/arc control renders disabled with a bilingual explanation (item 4). Uniform styling
// only — nothing here writes per-character `styles` (item 1).
//
// **Nothing is created from a stand-in.** Both inputs a new text object needs — a fill and a family
// — must come from real data before the button works: on vinyl `newObjectFill` answers `null` until
// a swatch is chosen (every vinyl fill must be a `VinylColor` row), and the family is whatever the
// §5.7 font query returned. Neither is defaulted to a literal, because a literal here is a value
// the server has no row for and refuses at the next quote — `design.vinyl_color_not_found` or
// `design.font_not_found` — on what is often the customer's first action (Rule 4).
const ALIGNMENTS = ["left", "center", "right", "justify"] as const;
const MIN_FONT_SIZE = 8;
const MAX_FONT_SIZE = 400;
// §5.7 outline width, in mm (1 canvas unit = 1 mm). The floor is a nominal value only — the server
// holds the real weeding minimum in the `configurator.min_vinyl_stroke_mm` Setting row and rejects a
// too-thin outline with `design.vinyl_stroke_too_thin` (Rule 4: the rule lives in the database, not
// here). `DEFAULT_STROKE_WIDTH` is what "add an outline" starts at, never applied automatically.
// §5.7 rotation presets. Stole prints usually run along the side, so the two 90° turns are the
// common cases and get first-class buttons; the numeric field covers anything between.
const ANGLE_PRESETS = [0, 90, 180, 270] as const;
// §5.7 curve: the slider's granularity. The range itself is `MAX_CURVATURE`, which the arc module
// and its Python twin share — the control is not free to offer a curvature the geometry does not
// define.
const CURVE_STEP = 5;
const MIN_STROKE_WIDTH = 0.1;
const MAX_STROKE_WIDTH = 20;
const DEFAULT_STROKE_WIDTH = 2;

export function TextTool() {
  const t = useTranslations("Configurator.textTool");
  const controllerRef = useCanvasController();
  const activeText = useConfiguratorStore((state) => state.activeText);
  const activeColor = useConfiguratorStore((state) => state.activeColor);
  const method = useConfiguratorStore((state) => state.selectedMethod);
  const textAngle = useConfiguratorStore((state) => state.textAngle);
  const setTextAngle = useConfiguratorStore((state) => state.setTextAngle);
  // The §7 field keys already on this design, pushed one-way by the canvas like `usedColors`. They
  // are offered for reuse, which is how the graduate's name lands on the second side panel under the
  // key it already has instead of under a typo (phase-6 Q1).
  const fieldKeys = useConfiguratorStore((state) => state.fieldKeys);
  // The key being typed for a *new* field. Tool-local: it is not part of the design until the
  // customer marks something with it, so it never goes near the store or the canvas.
  const [newFieldKey, setNewFieldKey] = useState("");

  const arabic = activeText ? isArabic(activeText.text) : false;
  // Fabric paints an outline only when both a colour and a width are set — the same pair the
  // validator and the renderer require, so the UI reads "stroked" exactly as the server does.
  const hasStroke = activeText !== null && activeText.stroke !== "" && activeText.strokeWidth > 0;
  // §5.7: filter to Arabic-supporting families when the text contains Arabic.
  const fonts = useQuery(fontsQuery(arabic ? true : undefined));

  // One gesture, two effects: turn the selected object now, and remember the angle so the *next*
  // "Add text" starts there too — which is the point, so a side print needs no manual rotation.
  const applyAngle = (angle: number) => {
    const normalised = ((angle % 360) + 360) % 360;
    setTextAngle(normalised);
    controllerRef.current?.rotateActive(normalised);
  };

  // With a selection the control mirrors that object; with none it shows the angle the next text
  // object will be created at. `textAngle` is null only in the moment before the canvas has pushed
  // the first panel's own default out — there is no canvas to rotate anything on yet either.
  const currentAngle = activeText ? activeText.angle : (textAngle ?? 0);

  // A key the canvas will accept, checked with the same predicate the validator's Python twin runs
  // (`lib/canvas/fields`). The button is disabled until it passes — but the canvas re-checks it and
  // the server re-checks it again, because a disabled button is an affordance, not a defence
  // (Rule 3).
  const typedKey = newFieldKey.trim();
  const typedKeyUsable = isFieldKey(typedKey);
  // A field can only be *reused* from somewhere else in the design; offering this object its own key
  // would be a button that does nothing.
  const reusableKeys = fieldKeys.filter((key) => key !== activeText?.personalizationField);

  const markField = (key: string | null) => {
    controllerRef.current?.setPersonalizationField(key);
    setNewFieldKey("");
  };

  // The two things a new object cannot be invented without. `fontFamily` is the first family the
  // §5.7 query offered — undefined while it is in flight, and for an Arabic-filtered query that
  // returned nothing, which is a shop-configuration problem rather than a default to paper over.
  const fill = newObjectFill(method, activeColor);
  const fontFamily = fonts.data?.[0]?.family_name;
  const canAddText = fill !== null && fontFamily !== undefined;

  const addText = () => {
    if (fill === null || fontFamily === undefined) return;
    controllerRef.current?.addText({
      fontFamily,
      fill,
      text: t("placeholder"),
    });
  };

  return (
    <section aria-labelledby="text-tool-heading" className="space-y-3">
      <h2 id="text-tool-heading" className="text-sm font-medium">
        {t("title")}
      </h2>

      <button
        type="button"
        onClick={addText}
        disabled={!canAddText}
        className="rounded-md border border-neutral-900 px-3 py-2 text-sm disabled:opacity-50"
      >
        {t("addText")}
      </button>
      {/* Two different reasons the button is off, said apart: one the customer fixes in a click,
          one only the shop can. */}
      {fill === null && <p className="text-xs text-neutral-600">{t("chooseColourFirst")}</p>}
      {fill !== null && fontFamily === undefined && !fonts.isPending && (
        <p role="alert" className="text-xs text-red-600">
          {t("noFontsAvailable")}
        </p>
      )}

      {/* Rotation sits outside the selection branch on purpose: setting it with nothing selected is
          how you choose the angle new text will be created at (a side print), and with something
          selected it turns that object too. Not part of `TextProps` — rotation belongs to every
          object type, so it goes through the controller's `rotateActive`, which re-clamps to the
          platen after the turn (§5.4). */}
      <div className="space-y-2 border-t pt-3">
        <span className="block text-xs text-neutral-600">{t("rotation")}</span>
        <div className="flex flex-wrap gap-1">
          {ANGLE_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              aria-pressed={Math.round(currentAngle) % 360 === preset}
              onClick={() => applyAngle(preset)}
              className={`rounded border px-2 py-1 text-xs ${
                Math.round(currentAngle) % 360 === preset
                  ? "border-neutral-900 ring-2 ring-neutral-900"
                  : "border-neutral-300"
              }`}
            >
              {t(`rotate${preset}`)}
            </button>
          ))}
        </div>
        <label className="block text-sm">
          <span className="mb-1 block text-xs text-neutral-600">{t("angle")}</span>
          <input
            type="number"
            min={0}
            max={359}
            value={Math.round(currentAngle)}
            onChange={(event) => {
              const angle = Number(event.target.value);
              if (Number.isFinite(angle)) applyAngle(angle);
            }}
            className="w-24 rounded border px-2 py-1 text-sm"
          />
        </label>
        <p className="text-xs text-neutral-500">{t("rotationHint")}</p>
      </div>

      {activeText === null ? (
        <p className="text-xs text-neutral-500">{t("noSelection")}</p>
      ) : (
        <div className="space-y-3">
          <label className="block text-sm">
            <span className="mb-1 block text-xs text-neutral-600">{t("font")}</span>
            <select
              value={activeText.fontFamily}
              onChange={(event) =>
                controllerRef.current?.updateActiveText({ fontFamily: event.target.value })
              }
              className="w-full rounded border px-2 py-1 text-sm"
            >
              {fonts.data?.map((font) => (
                <option key={font.id} value={font.family_name}>
                  {font.family_name}
                </option>
              ))}
            </select>
          </label>

          <label className="block text-sm">
            <span className="mb-1 block text-xs text-neutral-600">{t("size")}</span>
            <input
              type="number"
              min={MIN_FONT_SIZE}
              max={MAX_FONT_SIZE}
              value={Math.round(activeText.fontSize)}
              onChange={(event) => {
                const size = Number(event.target.value);
                if (Number.isFinite(size) && size >= MIN_FONT_SIZE && size <= MAX_FONT_SIZE) {
                  controllerRef.current?.updateActiveText({ fontSize: size });
                }
              }}
              className="w-24 rounded border px-2 py-1 text-sm"
            />
          </label>

          <div className="flex items-center gap-2">
            {/* A preview of the selected object's *own* fill. An object without one shows an empty
                swatch rather than a painted default — the swatch reports what is there, and
                painting a colour nothing is set to would be the same stand-in in miniature. */}
            <span
              className="inline-block h-5 w-5 rounded-full border"
              style={{ backgroundColor: activeText.fill || undefined }}
              aria-hidden
            />
            <button
              type="button"
              disabled={activeColor === null}
              onClick={() =>
                activeColor && controllerRef.current?.updateActiveText({ fill: activeColor })
              }
              className="rounded border px-2 py-1 text-sm disabled:opacity-50"
            >
              {t("applyColour")}
            </button>
          </div>

          {/* §5.7: the optional decorative outline. It is a second vinyl colour — its own cut layer,
              stock check and press pass (phase-5 Q6) — so the hint says so and the colour comes from
              the same picker as the fill, which the vinyl palette already constrains to stocked
              vinyl. Never applied on the customer's behalf; the server re-validates and re-prices. */}
          <div className="space-y-2 border-t pt-3">
            <span className="block text-xs text-neutral-600">{t("stroke")}</span>
            <p className="text-xs text-neutral-500">{t("strokeCostsAColour")}</p>

            <div className="flex items-center gap-2">
              {hasStroke ? (
                <span
                  className="inline-block h-5 w-5 rounded-full border"
                  style={{ backgroundColor: activeText.stroke }}
                  aria-hidden
                />
              ) : (
                <span className="text-xs text-neutral-500">{t("noStroke")}</span>
              )}
              <button
                type="button"
                disabled={activeColor === null}
                onClick={() =>
                  activeColor &&
                  controllerRef.current?.updateActiveText({
                    stroke: activeColor,
                    // Applying a colour to an outline that has no width would draw nothing, so give
                    // it a visible width in the same gesture.
                    strokeWidth: hasStroke ? activeText.strokeWidth : DEFAULT_STROKE_WIDTH,
                  })
                }
                className="rounded border px-2 py-1 text-sm disabled:opacity-50"
              >
                {t("applyStrokeColour")}
              </button>
            </div>

            {hasStroke && (
              <>
                <label className="block text-sm">
                  <span className="mb-1 block text-xs text-neutral-600">{t("strokeWidth")}</span>
                  <input
                    type="number"
                    min={MIN_STROKE_WIDTH}
                    max={MAX_STROKE_WIDTH}
                    step={0.1}
                    value={activeText.strokeWidth}
                    onChange={(event) => {
                      const width = Number(event.target.value);
                      if (
                        Number.isFinite(width) &&
                        width >= MIN_STROKE_WIDTH &&
                        width <= MAX_STROKE_WIDTH
                      ) {
                        controllerRef.current?.updateActiveText({ strokeWidth: width });
                      }
                    }}
                    className="w-24 rounded border px-2 py-1 text-sm"
                  />
                </label>

                <button
                  type="button"
                  onClick={() =>
                    controllerRef.current?.updateActiveText({ stroke: "", strokeWidth: 0 })
                  }
                  className="rounded border px-2 py-1 text-xs"
                >
                  {t("removeStroke")}
                </button>
              </>
            )}
          </div>

          {/* §5.8-2: letter spacing is unavailable on Arabic text — hide the control entirely. */}
          {!arabic && (
            <label className="block text-sm">
              <span className="mb-1 block text-xs text-neutral-600">{t("letterSpacing")}</span>
              <input
                type="number"
                value={Math.round(activeText.charSpacing)}
                onChange={(event) => {
                  const spacing = Number(event.target.value);
                  if (Number.isFinite(spacing)) {
                    controllerRef.current?.updateActiveText({ charSpacing: spacing });
                  }
                }}
                className="w-24 rounded border px-2 py-1 text-sm"
              />
            </label>
          )}

          <div>
            <span className="mb-1 block text-xs text-neutral-600">{t("alignment")}</span>
            <div className="flex gap-1">
              {ALIGNMENTS.map((alignment) => {
                // §5.8-3: justify is disabled for Arabic text.
                const disabled = arabic && alignment === "justify";
                const selected = activeText.textAlign === alignment;
                return (
                  <button
                    key={alignment}
                    type="button"
                    disabled={disabled}
                    aria-pressed={selected}
                    title={disabled ? t("justifyDisabledArabic") : undefined}
                    onClick={() =>
                      controllerRef.current?.updateActiveText({ textAlign: alignment })
                    }
                    className={`rounded border px-2 py-1 text-xs ${
                      selected ? "border-neutral-900 ring-2 ring-neutral-900" : "border-neutral-300"
                    } ${disabled ? "cursor-not-allowed opacity-50" : ""}`}
                  >
                    {t(`align.${alignment}`)}
                  </button>
                );
              })}
            </div>
          </div>

          {/* §5.7 curve/arc along a path — and §5.8 item 4, which makes it **Latin only**: on any
              text containing Arabic the control renders disabled with the explanation in Arabic
              *and* English (the §15 acceptance clause, which is why the message carries both
              languages in both locale files rather than relying on the current one). The canvas
              enforces the same rule independently, and the server rejects the combination outright
              — the client is never the authority (Rule 3). */}
          <div className="space-y-2 border-t pt-3">
            <label className="block text-sm">
              <span className="mb-1 block text-xs text-neutral-600">
                {t("curve")}
                {!arabic && ` (${Math.round(activeText.curvature)}%)`}
              </span>
              <input
                type="range"
                min={-MAX_CURVATURE}
                max={MAX_CURVATURE}
                step={CURVE_STEP}
                value={Math.round(activeText.curvature)}
                disabled={arabic}
                aria-disabled={arabic}
                title={arabic ? t("curveDisabledArabic") : undefined}
                onChange={(event) => {
                  const curvature = Number(event.target.value);
                  if (Number.isFinite(curvature)) controllerRef.current?.setCurve(curvature);
                }}
                className="w-full disabled:cursor-not-allowed disabled:opacity-50"
              />
            </label>
            {arabic ? (
              <p className="text-xs text-neutral-500">{t("curveDisabledArabic")}</p>
            ) : (
              <>
                <p className="text-xs text-neutral-500">{t("curveHint")}</p>
                {activeText.curvature !== 0 && (
                  <button
                    type="button"
                    onClick={() => controllerRef.current?.setCurve(0)}
                    className="rounded border px-2 py-1 text-xs"
                  >
                    {t("straighten")}
                  </button>
                )}
              </>
            )}
          </div>

          {/* §7 item 1 — the master design's personalised fields. The customer marks a text object
              with a **key**; the class list supplies the value per graduate and the *server* does the
              substitution at checkout, so what is typed into the box here is only a sample and no
              text a client authored can reach a print file (Rule 3). Two objects may carry one key
              and are filled in together — a stole hangs as two side panels and the name usually
              belongs on both (phase-6 Q1), which is what the reuse buttons are for.

              There is no list of key names in this file and no test for a particular one (Rule 4):
              the offered keys come from the customer's own design, and the cap on how many a design
              may have is a `Setting` the server enforces — a design over it comes back from the live
              quote as `design.too_many_fields`. */}
          <div className="space-y-2 border-t pt-3">
            <span className="block text-xs text-neutral-600">{t("field")}</span>
            <p className="text-xs text-neutral-500">{t("fieldHint")}</p>

            {activeText.personalizationField === null ? (
              <p className="text-xs text-neutral-500">{t("fieldNone")}</p>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                {/* The key is lowercase ASCII by construction, so it is shown `dir="ltr"` in both
                    locales: it is an identifier, not prose, and an Arabic page would otherwise
                    reorder a key like `dept_2` on screen. The toolbar around it still mirrors. */}
                <span
                  dir="ltr"
                  className="rounded bg-indigo-600 px-2 py-0.5 text-xs text-white"
                >
                  {activeText.personalizationField}
                </span>
                <button
                  type="button"
                  onClick={() => markField(null)}
                  className="rounded border px-2 py-1 text-xs"
                >
                  {t("unmarkField")}
                </button>
              </div>
            )}

            {reusableKeys.length > 0 && (
              <div>
                <span className="mb-1 block text-xs text-neutral-600">{t("fieldReuse")}</span>
                <div className="flex flex-wrap gap-1">
                  {reusableKeys.map((key) => (
                    <button
                      key={key}
                      type="button"
                      dir="ltr"
                      onClick={() => markField(key)}
                      className="rounded border border-neutral-300 px-2 py-1 text-xs"
                    >
                      {key}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <label className="block text-sm">
              <span className="mb-1 block text-xs text-neutral-600">{t("fieldNew")}</span>
              <span className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  dir="ltr"
                  value={newFieldKey}
                  onChange={(event) => setNewFieldKey(event.target.value)}
                  className="w-40 rounded border px-2 py-1 text-sm"
                />
                <button
                  type="button"
                  disabled={!typedKeyUsable}
                  onClick={() => markField(typedKey)}
                  className="rounded border px-2 py-1 text-sm disabled:opacity-50"
                >
                  {t("markField")}
                </button>
              </span>
            </label>
            <p className="text-xs text-neutral-500">{t("fieldKeyHint")}</p>
          </div>

          <button
            type="button"
            onClick={() => controllerRef.current?.deleteActive()}
            className="block rounded border border-red-600 px-2 py-1 text-xs text-red-600"
          >
            {t("delete")}
          </button>
        </div>
      )}
    </section>
  );
}
