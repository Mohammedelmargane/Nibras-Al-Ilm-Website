"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";

import { eyeDropperSupported, pickColour } from "../../lib/configurator/eyedropper";
import { SUBLIMATION_START_FILL } from "../../lib/configurator/fill";
import { useConfiguratorStore } from "../../lib/store/configurator";

// Sublimation colour control (SPEC §5.1): a full hex/RGB picker (sublimation can print any colour)
// plus the persistent note that screen colours are approximate versus printed output. The selected
// colour is held in the store for T10's text tool to paint with; nothing is priced here (Rule 2).
// The starting value is the picker's own initial value, not a rule colour — and it is shared with
// the two creation tools (`lib/configurator/fill`) so "nothing chosen yet" looks the same wherever
// it is asked.
//
// **The eyedropper is §5.1's other half** ("a full hex/RGB picker plus an eyedropper"), and it is
// offered only where the browser has the API: Chromium has it, Firefox and Safari do not, so the
// button is absent there rather than present and inert. Support is resolved *after* mount — the
// server cannot know what the browser has, and branching on it during render would be a hydration
// mismatch.

export function SublimationColor() {
  const t = useTranslations("Configurator");
  const activeColor = useConfiguratorStore((state) => state.activeColor);
  const setActiveColor = useConfiguratorStore((state) => state.setActiveColor);
  const value = activeColor ?? SUBLIMATION_START_FILL;

  // `false` until mount, so the server and the first client render agree; a Chromium browser then
  // reveals the button on the effect pass.
  const [canPick, setCanPick] = useState(false);
  useEffect(() => setCanPick(eyeDropperSupported()), []);

  const pick = async () => {
    const picked = await pickColour();
    // `null` is "cancelled" or "unavailable" — both leave the chosen colour exactly as it was.
    if (picked) setActiveColor(picked);
  };

  return (
    <section aria-labelledby="sublimation-heading" className="space-y-2">
      <h2 id="sublimation-heading" className="text-sm font-medium">
        {t("color.title")}
      </h2>
      <div className="flex items-center gap-2">
        <input
          type="color"
          value={value}
          onChange={(event) => setActiveColor(event.target.value)}
          aria-label={t("color.pick")}
          className="h-9 w-12 rounded border"
        />
        <input
          type="text"
          value={value}
          onChange={(event) => setActiveColor(event.target.value)}
          aria-label={t("color.hex")}
          className="w-28 rounded border px-2 py-1 text-sm"
        />
        {canPick && (
          <button
            type="button"
            onClick={() => void pick()}
            aria-label={t("color.eyedropper")}
            title={t("color.eyedropper")}
            className="rounded border px-2 py-1 text-sm"
          >
            {t("color.eyedropperLabel")}
          </button>
        )}
      </div>
      <p className="text-xs text-neutral-500">{t("sublimation.note")}</p>
    </section>
  );
}
