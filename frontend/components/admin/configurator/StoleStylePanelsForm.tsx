"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";

import {
  replaceStoleStylePanels,
  type AdminStoleStyle,
  type CrossAlign,
} from "../../../lib/api/admin-configurator";
import {
  panelToForm,
  repeatedRoles,
  toGeometryInput,
  type PanelFormState,
} from "../../../lib/admin/stole-style";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import { PanelListEditor } from "./PanelListEditor";

// Re-cut an existing style: replace its whole geometry through
// `PUT /admin/configurator/stole-styles/{id}/panels`.
//
// **This is the form that can be refused.** Once any design references the style the geometry
// freezes (phase-7 D24): a saved design's coordinates are absolute canvas millimetres, so moving a
// panel under it changes where its ink lands without touching the design. The server answers
// `admin.style_in_use` and the message says what the shop does instead — retire this cut and add
// the new one, which is the operation that leaves existing designs alone.
//
// **The freeze cannot be predicted here**, and deliberately is not guessed at: whether a design
// references a style is not something the admin API exposes (nor should it — a customer's saved
// work is not admin inventory), so this form is always offered and the refusal is the answer. A
// disabled button with a guessed reason would be wrong in both directions.

export function StoleStylePanelsForm({
  style,
  onDone,
}: {
  style: AdminStoleStyle;
  onDone: () => void;
}) {
  const t = useTranslations("AdminConfigurator");
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const [panels, setPanels] = useState<PanelFormState[]>(() => style.panels.map(panelToForm));
  const [panelGapMm, setPanelGapMm] = useState(String(style.panel_gap_mm));
  const [crossAlign, setCrossAlign] = useState<CrossAlign>(style.cross_align);

  const mutation = useMutation({
    mutationFn: () =>
      replaceStoleStylePanels(
        style.id,
        toGeometryInput(panels, panelGapMm, crossAlign),
        csrfToken ?? "",
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-stole-styles"] });
      onDone();
    },
  });

  const hasRepeatedRole = repeatedRoles(panels).length > 0;

  return (
    <form
      className="space-y-4 rounded border p-4"
      onSubmit={(event) => {
        event.preventDefault();
        mutation.mutate();
      }}
    >
      <h2 className="text-lg font-bold">{t("stoleStyles.panelsEditTitle")}</h2>
      <p className="max-w-prose text-sm text-neutral-600">{t("stoleStyles.panelsFreezeNote")}</p>

      <PanelListEditor
        panels={panels}
        onPanelsChange={setPanels}
        panelGapMm={panelGapMm}
        onPanelGapChange={setPanelGapMm}
        crossAlign={crossAlign}
        onCrossAlignChange={setCrossAlign}
      />

      {mutation.isError && (
        <p className="text-sm text-red-600" role="alert">
          {errorMessage(mutation.error)}
        </p>
      )}

      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={mutation.isPending || hasRepeatedRole}
          className="rounded bg-black px-4 py-2 text-white disabled:opacity-50"
        >
          {mutation.isPending ? t("saving") : t("stoleStyles.savePanels")}
        </button>
        <button type="button" onClick={onDone} className="rounded border px-4 py-2">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
