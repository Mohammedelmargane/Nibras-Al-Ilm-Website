"use client";

import { useEffect, useRef } from "react";
import { useTranslations } from "next-intl";
import dynamic from "next/dynamic";

import { printMethodSchema } from "../../lib/api/configurator";
import { getDesign } from "../../lib/api/designs";
import { useConfiguratorStore } from "../../lib/store/configurator";
import { CanvasControllerProvider } from "./CanvasControllerContext";
import { ConfiguratorCanvas } from "./ConfiguratorCanvas";
import { DesignActions } from "./DesignActions";
import { HistoryControls } from "./HistoryControls";
import { MethodSelector } from "./MethodSelector";
import { PricePanel } from "./PricePanel";
import { ColourPicker, StylePicker } from "./StylePicker";
import { SublimationColor } from "./SublimationColor";
import { TextTool } from "./TextTool";
import { ToolPanel } from "./ToolPanel";
import { VinylPalette } from "./VinylPalette";

// The clip-art library is lazy-loaded (§14): its chunk (picker + SVG thumbnails) is kept out of the
// initial /configure bundle and fetched only once a stole is picked and the toolbar renders.
function ClipArtPickerLoading() {
  const t = useTranslations("Configurator.clipArt");
  return <p className="text-sm text-neutral-500">{t("loading")}</p>;
}
const ClipArtPicker = dynamic(() => import("./ClipArtPicker").then((mod) => mod.ClipArtPicker), {
  ssr: false,
  loading: () => <ClipArtPickerLoading />,
});

// The template library is lazy-loaded for the same reason (§14) and, unlike the tools below, it
// mounts before a stole is chosen — a template *is* how a customer chooses one.
function TemplatePickerLoading() {
  const t = useTranslations("Configurator.templates");
  return <p className="text-sm text-neutral-500">{t("loading")}</p>;
}
const TemplatePicker = dynamic(
  () => import("./TemplatePicker").then((mod) => mod.TemplatePicker),
  { ssr: false, loading: () => <TemplatePickerLoading /> },
);

// The image tool is lazy-loaded for the same reason (§14) and mounts only on sublimation, so a
// vinyl design never pays for its chunk at all.
function ImageToolLoading() {
  const t = useTranslations("Configurator.imageTool");
  return <p className="text-sm text-neutral-500">{t("loading")}</p>;
}
const ImageTool = dynamic(() => import("./ImageTool").then((mod) => mod.ImageTool), {
  ssr: false,
  loading: () => <ImageToolLoading />,
});

// The configurator shell (SPEC §5). Composes the rule-engine controls (T9) + the text tool +
// save/add-to-cart (T10) + the T8 canvas. Layout is logical (a flex row), so under RTL the toolbar
// and canvas columns swap sides while canvas geometry never flips (§12). CanvasControllerProvider
// shares the imperative Fabric handle from StoleCanvas up to the toolbar (Rule 6 — imperative, not
// reactive). `resumeDesignId` (the `?design=` param) restores a saved design.
export function ConfiguratorView({ resumeDesignId }: { resumeDesignId?: string }) {
  const selectedStoleId = useConfiguratorStore((state) => state.selectedStoleId);
  const method = useConfiguratorStore((state) => state.selectedMethod);
  const resumedRef = useRef(false);

  // Resume once: fetch the saved design, set its stole/method/id, and stage its canvas for the canvas
  // to load on mount (§5.3). Owner-scoped — a design this session can't see 404s and is ignored.
  useEffect(() => {
    if (!resumeDesignId || resumedRef.current) return;
    resumedRef.current = true;
    const store = useConfiguratorStore.getState();
    void getDesign(resumeDesignId)
      .then((design) => {
        const parsedMethod = printMethodSchema.safeParse(design.method);
        // A design is saved against the pair's id; the two pickers are restored from it once the
        // catalogue has loaded (ColourPicker back-fills style and colour from `pairOfStole`).
        store.resolveStole(design.stole_base_id);
        store.selectMethod(parsedMethod.success ? parsedMethod.data : null);
        store.setDesignId(design.id);
        store.setPendingResume(design.canvas_json);
        store.setDirty(false);
      })
      .catch(() => {});
  }, [resumeDesignId]);

  return (
    <CanvasControllerProvider>
      {/* The canvas comes **first in source order** so that on a phone — where `ToolPanel` is a
          fixed bottom sheet and out of the flow entirely — the design is the page, and the reading
          order matches what is on screen top to bottom. `md:order-*` puts the two columns back the
          way round they have always been from `md` up, so the desktop layout is unchanged.
          `pb-28` below md keeps the collapsed sheet from covering the bottom of the canvas. */}
      <div className="mx-auto flex max-w-5xl flex-col gap-6 p-4 pb-28 md:flex-row md:pb-4">
        <div className="flex-1 md:order-2">
          <ConfiguratorCanvas />
        </div>
        <ToolPanel>
          {/* §5.7: the fastest path to conversion, so it comes first. Loading a template sets the
              stole and the method too, which is why it sits above the pickers rather than among
              the editing tools. */}
          <TemplatePicker />
          <StylePicker />
          <ColourPicker />
          {selectedStoleId !== null && (
            <>
              <MethodSelector />
              {method === "sublimation" && <SublimationColor />}
              {method === "vinyl" && <VinylPalette />}
              {/* §5.3 undo/redo. Above the editing tools because it acts on the canvas as a
                  whole, not on the selected object the tools below it edit. */}
              <HistoryControls />
              <TextTool />
              <ClipArtPicker />
              {/* §5.7: a customer image is permitted for sublimation only — vinyl cannot
                  reproduce a photograph — so the tool is absent rather than disabled on vinyl. */}
              {method === "sublimation" && <ImageTool />}
              <PricePanel />
              <DesignActions />
            </>
          )}
        </ToolPanel>
      </div>
    </CanvasControllerProvider>
  );
}
