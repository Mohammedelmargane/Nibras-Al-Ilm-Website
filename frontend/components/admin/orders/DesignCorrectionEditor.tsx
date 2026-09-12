"use client";

import { useEffect, useRef } from "react";
import { useTranslations } from "next-intl";
import dynamic from "next/dynamic";

import { printMethodSchema } from "../../../lib/api/configurator";
import type { AdminOrderDesign } from "../../../lib/api/admin-orders";
import { useConfiguratorStore } from "../../../lib/store/configurator";
import { CanvasControllerProvider } from "../../configurator/CanvasControllerContext";
import { ConfiguratorCanvas } from "../../configurator/ConfiguratorCanvas";
import { HistoryControls } from "../../configurator/HistoryControls";
import { SublimationColor } from "../../configurator/SublimationColor";
import { TextTool } from "../../configurator/TextTool";
import { VinylPalette } from "../../configurator/VinylPalette";

// The artwork editor for a placed order (T37) — the customer's canvas and tools, without the
// pickers that would change what was sold.
//
// **What is absent, and why it is absent rather than disabled.** No template picker, no style or
// colour picker, no method selector, no price panel, no save-and-add-to-cart. A correction may
// change the artwork and nothing else — the stole, the print method, the frozen panel geometry and
// the price are the sale — so offering those controls would be asking a question whose only honest
// answer is no. A change to any of them is a different sale, whose route is cancel and re-order.
//
// **Rule 6 is unchanged here.** Fabric owns the geometry, the store owns the configuration, and the
// sync is one-way canvas → store. This component seeds the store once on mount and then reads
// nothing back into the canvas; the panel above it submits `store.canvasJson`, the debounced
// snapshot that sync produces.
const ClipArtPicker = dynamic(
  () => import("../../configurator/ClipArtPicker").then((mod) => mod.ClipArtPicker),
  { ssr: false },
);

export function DesignCorrectionEditor({ design }: { design: AdminOrderDesign }) {
  const t = useTranslations("AdminOrders.correction");
  const method = useConfiguratorStore((state) => state.selectedMethod);
  const seeded = useRef(false);

  // Seed once from the **frozen** snapshot: the stole and method the order was sold with, and the
  // artwork it will actually print. `setDesignId(null)` because this is not a customer `Design`
  // row and nothing here may autosave to one — the only way out is the correction route.
  useEffect(() => {
    if (seeded.current) return;
    seeded.current = true;
    const store = useConfiguratorStore.getState();
    const parsed = printMethodSchema.safeParse(design.method);
    store.resolveStole(design.stole_base_id);
    store.selectMethod(parsed.success ? parsed.data : null);
    store.setDesignId(null);
    store.setPendingResume(design.canvas_json);
    store.setDirty(false);
  }, [design]);

  return (
    <CanvasControllerProvider>
      <div className="flex flex-col gap-4 md:flex-row">
        <div className="flex-1 md:order-2">
          <ConfiguratorCanvas />
        </div>
        <div className="flex flex-col gap-4 md:order-1 md:w-72">
          <p className="text-xs text-gray-500">{t("lockedFields")}</p>
          <HistoryControls />
          <TextTool />
          <ClipArtPicker />
          {/* The method's own colour tool, and only that one: §5.7 makes a customer image
              sublimation-only, and a placed order's method cannot change here. */}
          {method === "sublimation" && <SublimationColor />}
          {method === "vinyl" && <VinylPalette />}
        </div>
      </div>
    </CanvasControllerProvider>
  );
}
