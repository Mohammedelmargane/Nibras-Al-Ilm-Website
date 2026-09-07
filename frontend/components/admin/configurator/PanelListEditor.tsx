"use client";

import { useLocale, useTranslations } from "next-intl";

import {
  CROSS_ALIGNS,
  LINE_POLICIES,
  PANEL_ROLES,
  TEXT_ALIGNS,
  TEXT_ORIENTATIONS,
  panelRoleSchema,
  crossAlignSchema,
  linePolicySchema,
  textAlignSchema,
  textOrientationSchema,
  type CrossAlign,
} from "../../../lib/api/admin-configurator";
import { blankPanel, repeatedRoles, type PanelFormState } from "../../../lib/admin/stole-style";
import { formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import type { Locale } from "../../../i18n/routing";

// A stole style's geometry, edited as the list it is (SPEC §3, §5.4).
//
// **Controlled and stateless**, because the same editor serves two different requests: at create it
// is part of the style's own POST, and afterwards it is the body of
// `PUT /stole-styles/{id}/panels`, which the server refuses once a design references the style
// (phase-7 D24). Owning no state is what lets the edit screen keep the two saves apart — a label
// change must not be lost because the geometry is frozen.
//
// Order is meaningful: the array *is* the panels' left-to-right position on the canvas and the
// order production artefacts are emitted in, so the list moves rows rather than exposing a position
// field the server would ignore anyway.
//
// Every dimension is a shop measurement typed in millimetres (Rule 4 — a new platen is never a
// deploy); every behaviour is a fixed vocabulary rendered through message keys, so no role or
// wrapping policy is spelled out here.

export function PanelListEditor({
  panels,
  onPanelsChange,
  panelGapMm,
  onPanelGapChange,
  crossAlign,
  onCrossAlignChange,
}: {
  panels: PanelFormState[];
  onPanelsChange: (panels: PanelFormState[]) => void;
  panelGapMm: string;
  onPanelGapChange: (value: string) => void;
  crossAlign: CrossAlign;
  onCrossAlignChange: (value: CrossAlign) => void;
}) {
  const t = useTranslations("AdminConfigurator");
  const locale = useLocale() as Locale;

  // The ordinal in a print area's name goes through the shared formatter like every other number
  // the UI shows (§12): the 2026-08-29 numeral decision maps *both* locales to Latin digits, and a
  // bare `{position}` would instead take whatever numbering system the runtime's ICU happens to
  // default `ar` to. Passing a formatted string keeps the message a substitution, not a format.
  const numeralSystem = numeralSystemForLocale(locale);
  const position = (index: number) => formatNumber(index + 1, { locale, numeralSystem });

  const repeated = repeatedRoles(panels);

  const updatePanel = (index: number, patch: Partial<PanelFormState>) =>
    onPanelsChange(panels.map((panel, at) => (at === index ? { ...panel, ...patch } : panel)));

  const movePanel = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= panels.length) return;
    const next = [...panels];
    [next[index], next[target]] = [next[target], next[index]];
    onPanelsChange(next);
  };

  return (
    <fieldset className="space-y-4 rounded border p-4">
      <legend className="px-1 text-sm font-medium">{t("stoleStyles.panelsTitle")}</legend>
      <p className="max-w-prose text-sm text-neutral-600">{t("stoleStyles.panelsIntro")}</p>

      {panels.map((panel, index) => (
        // A fieldset per panel, so every control inside it is addressed by the print area it
        // belongs to — the same name the heading gives — rather than by its position in the page.
        <fieldset key={index} className="space-y-3 rounded border p-3">
          <legend className="px-1 text-sm font-medium">
            {t("stoleStyles.panelHeading", { position: position(index) })}
          </legend>
          <div className="flex flex-wrap items-center justify-end gap-3">
            <button
              type="button"
              onClick={() => movePanel(index, -1)}
              disabled={index === 0}
              className="text-sm underline disabled:no-underline disabled:opacity-40"
            >
              {t("stoleStyles.movePanelEarlier")}
            </button>
            <button
              type="button"
              onClick={() => movePanel(index, 1)}
              disabled={index === panels.length - 1}
              className="text-sm underline disabled:no-underline disabled:opacity-40"
            >
              {t("stoleStyles.movePanelLater")}
            </button>
            <button
              type="button"
              onClick={() => onPanelsChange(panels.filter((_, at) => at !== index))}
              // A style with no print area has nowhere for a customer's ink to go, which the
              // layout module refuses rather than defaults — so the last panel cannot be removed.
              disabled={panels.length === 1}
              className="text-sm underline disabled:no-underline disabled:opacity-40"
            >
              {t("stoleStyles.removePanel")}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="block">
              <span className="mb-1 block text-sm">{t("stoleStyles.roleLabel")}</span>
              <select
                value={panel.role}
                onChange={(event) =>
                  updatePanel(index, { role: panelRoleSchema.parse(event.target.value) })
                }
                className="w-full rounded border px-3 py-2"
              >
                {PANEL_ROLES.map((role) => (
                  <option key={role} value={role}>
                    {t(`panelRoles.${role}`)}
                  </option>
                ))}
              </select>
            </label>

            <label className="block">
              <span className="mb-1 block text-sm">{t("stoleStyles.widthLabel")}</span>
              <input
                type="number"
                min={1}
                step={1}
                required
                value={panel.widthMm}
                onChange={(event) => updatePanel(index, { widthMm: event.target.value })}
                className="w-full rounded border px-3 py-2"
              />
            </label>

            <label className="block">
              <span className="mb-1 block text-sm">{t("stoleStyles.heightLabel")}</span>
              <input
                type="number"
                min={1}
                step={1}
                required
                value={panel.heightMm}
                onChange={(event) => updatePanel(index, { heightMm: event.target.value })}
                className="w-full rounded border px-3 py-2"
              />
            </label>

            <label className="block">
              <span className="mb-1 block text-sm">{t("stoleStyles.orientationLabel")}</span>
              <select
                value={panel.orientation}
                onChange={(event) =>
                  updatePanel(index, {
                    orientation: textOrientationSchema.parse(event.target.value),
                  })
                }
                className="w-full rounded border px-3 py-2"
              >
                {TEXT_ORIENTATIONS.map((orientation) => (
                  <option key={orientation} value={orientation}>
                    {t(`orientations.${orientation}`)}
                  </option>
                ))}
              </select>
            </label>

            <label className="block">
              <span className="mb-1 block text-sm">{t("stoleStyles.linePolicyLabel")}</span>
              <select
                value={panel.linePolicy}
                onChange={(event) =>
                  updatePanel(index, { linePolicy: linePolicySchema.parse(event.target.value) })
                }
                className="w-full rounded border px-3 py-2"
              >
                {LINE_POLICIES.map((policy) => (
                  <option key={policy} value={policy}>
                    {t(`linePolicies.${policy}`)}
                  </option>
                ))}
              </select>
            </label>

            <label className="block">
              <span className="mb-1 block text-sm">{t("stoleStyles.alignLabel")}</span>
              <select
                value={panel.defaultAlign}
                onChange={(event) =>
                  updatePanel(index, { defaultAlign: textAlignSchema.parse(event.target.value) })
                }
                className="w-full rounded border px-3 py-2"
              >
                {TEXT_ALIGNS.map((align) => (
                  <option key={align} value={align}>
                    {t(`aligns.${align}`)}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </fieldset>
      ))}

      <button
        type="button"
        onClick={() => onPanelsChange([...panels, blankPanel(panels.map((panel) => panel.role))])}
        className="rounded border px-3 py-2"
      >
        {t("stoleStyles.addPanel")}
      </button>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-sm">{t("stoleStyles.gap")}</span>
          <input
            type="number"
            min={0}
            step={1}
            required
            value={panelGapMm}
            onChange={(event) => onPanelGapChange(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("stoleStyles.crossAlign")}</span>
          <select
            value={crossAlign}
            onChange={(event) => onCrossAlignChange(crossAlignSchema.parse(event.target.value))}
            className="w-full rounded border px-3 py-2"
          >
            {CROSS_ALIGNS.map((align) => (
              <option key={align} value={align}>
                {t(`crossAligns.${align}`)}
              </option>
            ))}
          </select>
        </label>
      </div>

      {repeated.length > 0 && (
        // The server refuses this too (`admin.duplicate_panel_role`); saying it here means the
        // admin sees which role is doubled while the rows are still in front of them.
        <p className="text-sm text-red-600" role="alert">
          {t("stoleStyles.duplicateRole", {
            roles: repeated.map((role) => t(`panelRoles.${role}`)).join(t("listSeparator")),
          })}
        </p>
      )}
    </fieldset>
  );
}
