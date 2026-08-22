"use client";

import { useConfiguratorStore } from "../../lib/store/configurator";
import { ConfiguratorCanvas } from "./ConfiguratorCanvas";
import { MethodSelector } from "./MethodSelector";
import { PricePanel } from "./PricePanel";
import { StolePicker } from "./StolePicker";
import { SublimationColor } from "./SublimationColor";
import { VinylPalette } from "./VinylPalette";

// The configurator shell (SPEC §5.1). Composes the rule-engine controls + the T8 canvas. Layout is
// logical (a flex row), so under RTL the toolbar column and canvas column swap sides while the
// canvas geometry itself never flips (§12 — the canvas/toolbar split). The colour control shown
// follows the selected method (§5.1: sublimation → hex picker, vinyl → stock swatches). T10 extends
// this with the text tool + save/add-to-cart.
export function ConfiguratorView() {
  const selectedStoleId = useConfiguratorStore((state) => state.selectedStoleId);
  const method = useConfiguratorStore((state) => state.selectedMethod);

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6 p-4 md:flex-row">
      <div className="flex-1 space-y-6">
        <StolePicker />
        {selectedStoleId !== null && (
          <>
            <MethodSelector />
            {method === "sublimation" && <SublimationColor />}
            {method === "vinyl" && <VinylPalette />}
            <PricePanel />
          </>
        )}
      </div>
      <div className="flex-1">
        <ConfiguratorCanvas />
      </div>
    </div>
  );
}
