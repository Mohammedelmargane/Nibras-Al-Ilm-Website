"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import dynamic from "next/dynamic";

import { stolesQuery } from "../../lib/api/queries";
import { useConfiguratorStore } from "../../lib/store/configurator";
import type { Locale } from "../../i18n/routing";
import type {
  CrossAlign,
  LinePolicy,
  PanelRole,
  TextAlign,
  TextOrientation,
} from "../../lib/canvas/panels";

// Host for the Fabric canvas (SPEC §5.3/§5.4). It resolves the active stole from the store's
// `selectedStoleId` + the TanStack inventory query (server data stays in TanStack, never copied
// into Zustand — §5.2) and renders StoleCanvas with the stole's physical mm dimensions + colour.
//
// StoleCanvas is imported `dynamic(…, { ssr: false })` — Fabric touches `window` at import and
// would crash the server render (§5.3). Keeping the `dynamic()` call at module scope avoids
// recreating the lazy component on every render.
const StoleCanvas = dynamic(() => import("./StoleCanvas"), {
  ssr: false,
  loading: () => <CanvasNotice messageKey="canvasLoading" />,
});

// A centred, localized placeholder for the loading and no-stole states. Client-side (the dynamic
// loader renders it), so `useTranslations` is available; no user-facing literals (§12).
function CanvasNotice({ messageKey }: { messageKey: "canvasLoading" | "selectStolePrompt" }) {
  const t = useTranslations("Configurator");
  return (
    <div className="flex min-h-40 items-center justify-center p-6 text-center text-sm text-neutral-500">
      {t(messageKey)}
    </div>
  );
}

export function ConfiguratorCanvas() {
  const t = useTranslations("Configurator");
  const locale = useLocale() as Locale;
  const selectedStoleId = useConfiguratorStore((state) => state.selectedStoleId);
  const stoles = useQuery(stolesQuery(locale));

  if (stoles.isPending) {
    return <CanvasNotice messageKey="canvasLoading" />;
  }

  // The canvas needs both halves of the pair: the style for its panel geometry, the colour for the
  // §5.6 stole silhouette's tint (§5.4 / §5.6).
  const pair = stoles.data?.stoles.find((candidate) => candidate.id === selectedStoleId);
  const style = stoles.data?.styles.find((candidate) => candidate.id === pair?.style_id);
  const colour = stoles.data?.colours.find((candidate) => candidate.id === pair?.colour_id);
  if (!pair || !style || !colour) {
    return <CanvasNotice messageKey="selectStolePrompt" />;
  }

  // Keyed on the **style**, not the stole id: two panels is a different drawing surface from one,
  // and a differently-sized back panel is a different surface again. A canvas rebuild is only
  // warranted when that surface changes; a colour change is just a different swatch behind the
  // same print areas, and StoleCanvas retints the silhouettes in place. Keying on `stole.id` meant
  // every colour click tore the canvas down and reloaded the design through `loadFromJSON` — a
  // serialise/reload round-trip that produced two separate disposal races (2026-08-27). All four
  // seeded colours share the standard cut, so in practice this removes the remount entirely; a
  // stole offered in another style still gets a clean re-init, and the design is staged across it.
  return (
    <StoleCanvas
      key={style.id}
      style={{
        panels: style.panels.map((panel) => ({
          role: panel.role as PanelRole,
          widthMm: panel.print_area_width_mm,
          heightMm: panel.print_area_height_mm,
          orientation: panel.orientation as TextOrientation,
          linePolicy: panel.line_policy as LinePolicy,
          defaultAlign: panel.default_align as TextAlign,
        })),
        gapMm: style.panel_gap_mm,
        crossAlign: style.cross_align as CrossAlign,
      }}
      stoleHex={colour.hex}
      label={t("canvasLabel", { stole: colour.name })}
    />
  );
}
