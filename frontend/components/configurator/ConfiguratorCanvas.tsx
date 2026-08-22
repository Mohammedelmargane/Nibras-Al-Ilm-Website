"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import dynamic from "next/dynamic";

import { stolesQuery } from "../../lib/api/queries";
import { useConfiguratorStore } from "../../lib/store/configurator";
import type { Locale } from "../../i18n/routing";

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

  const stole = stoles.data?.stoles.find((candidate) => candidate.id === selectedStoleId);
  if (!stole) {
    return <CanvasNotice messageKey="selectStolePrompt" />;
  }

  // key={stole.id}: a stole change remounts the canvas so it re-inits cleanly from the new props,
  // rather than an effect syncing store → Fabric (Rule 6).
  return (
    <StoleCanvas
      key={stole.id}
      widthMm={stole.print_area_width_mm}
      heightMm={stole.print_area_height_mm}
      backdropHex={stole.hex}
      label={t("canvasLabel", { stole: stole.name })}
    />
  );
}
