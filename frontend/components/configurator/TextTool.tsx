"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { fontsQuery } from "../../lib/api/queries";
import { isArabic } from "../../lib/arabic";
import { useConfiguratorStore } from "../../lib/store/configurator";
import { useCanvasController } from "./CanvasControllerContext";

// The text tool (SPEC §5.7 / §5.8). Adds/edits a text object through the imperative canvas
// controller (Rule 6 — event handlers, never a store→Fabric effect). The §5.8 Arabic constraints
// are enforced here in the UI **and** on the canvas **and** by the T5 validator: when the active
// text is Arabic the letter-spacing control is hidden (item 2), justify is disabled (item 3), and
// the curve/arc control renders disabled with a bilingual tooltip (item 4). Uniform styling only —
// nothing here writes per-character `styles` (item 1).
const ALIGNMENTS = ["left", "center", "right", "justify"] as const;
const DEFAULT_FILL = "#000000";
const MIN_FONT_SIZE = 8;
const MAX_FONT_SIZE = 400;

export function TextTool() {
  const t = useTranslations("Configurator.textTool");
  const controllerRef = useCanvasController();
  const activeText = useConfiguratorStore((state) => state.activeText);
  const activeColor = useConfiguratorStore((state) => state.activeColor);

  const arabic = activeText ? isArabic(activeText.text) : false;
  // §5.7: filter to Arabic-supporting families when the text contains Arabic.
  const fonts = useQuery(fontsQuery(arabic ? true : undefined));

  const addText = () => {
    const fontFamily = fonts.data?.[0]?.family_name ?? "Cairo";
    controllerRef.current?.addText({ fontFamily, fill: activeColor ?? DEFAULT_FILL });
  };

  return (
    <section aria-labelledby="text-tool-heading" className="space-y-3">
      <h2 id="text-tool-heading" className="text-sm font-medium">
        {t("title")}
      </h2>

      <button
        type="button"
        onClick={addText}
        className="rounded-md border border-neutral-900 px-3 py-2 text-sm"
      >
        {t("addText")}
      </button>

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
            <span
              className="inline-block h-5 w-5 rounded-full border"
              style={{ backgroundColor: activeText.fill || DEFAULT_FILL }}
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
                    onClick={() => controllerRef.current?.updateActiveText({ textAlign: alignment })}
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

          {/* §5.8-4: curved/arc text is disabled for Arabic (bilingual tooltip). Curved text itself
              is a Phase-5 feature, so the control is disabled in Phase 3 regardless. */}
          <button
            type="button"
            disabled
            aria-disabled
            title={arabic ? t("curveDisabledArabic") : t("curveDisabled")}
            className="cursor-not-allowed rounded border px-2 py-1 text-xs opacity-50"
          >
            {t("curve")}
          </button>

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
