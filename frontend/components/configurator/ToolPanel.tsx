"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";

// The configurator's toolbar shell (SPEC §14 — "a bottom sheet toolbar rather than a desktop
// side panel"). One shell, two layouts: a static side column from `md` up, a fixed bottom sheet
// below it.
//
// **One control set, not two (phase-5 Q12).** `children` is rendered exactly once and is the same
// tree in both layouts — the tools do not know which one they are in. A second mobile tree would
// mean every future control written twice, and the pair drifting the first time only one of them is
// updated. The cost is that the sheet cannot re-order or abbreviate individual controls; the tools
// stay responsive on their own, which they already are.
//
// **RTL (§12).** This is toolbar, so it mirrors with `dir` — and it does so purely by using logical
// properties, which is why there is nothing here to flip by hand. The canvas outside it does not
// mirror, and that asymmetry is the point: the sheet's controls swap sides between `/ar` and `/en`
// while the design under them does not move a millimetre. `inset-x-0` and `bottom-0` are
// axis-neutral and block-axis respectively, so neither is a physical-property violation.
export function ToolPanel({ children }: { children: React.ReactNode }) {
  const t = useTranslations("Configurator.toolPanel");
  const bodyId = useId();
  // Open by default: before a stole is picked, this panel *is* the page — the style, colour and
  // template pickers all live in it, and there is nothing on the canvas to look at yet. Local
  // component state, never the configurator store: which way a piece of furniture is folded is not
  // part of the design session, and putting it in the store would be one more thing a resumed
  // design could disagree with.
  const [open, setOpen] = useState(true);

  return (
    <div
      className={[
        // Below md: a sheet pinned to the bottom of the viewport, above the canvas and below any
        // dialog. `max-h` in `svh` so the mobile URL bar collapsing does not clip the last control.
        "fixed inset-x-0 bottom-0 z-30 flex max-h-[80svh] flex-col",
        "border-t border-neutral-200 bg-white shadow-[0_-2px_12px_rgba(0,0,0,0.08)]",
        // From md up: back into the flow as the column it has always been, sized and ordered as
        // one half of the configurator row, with every sheet affordance dropped.
        "md:static md:z-auto md:order-1 md:max-h-none md:flex-1",
        "md:border-0 md:bg-transparent md:shadow-none",
      ].join(" ")}
    >
      {/* The sheet's handle. `md:hidden` rather than conditionally rendered, so the control set
          below stays one tree across the breakpoint — a re-render at 768 px must not remount the
          tools and lose, say, a half-typed search term in the clip-art picker. */}
      <button
        type="button"
        onClick={() => setOpen((current) => !current)}
        aria-expanded={open}
        aria-controls={bodyId}
        className={[
          "flex w-full items-center justify-between gap-3",
          "px-4 py-3 text-sm font-medium md:hidden",
        ].join(" ")}
      >
        <span aria-hidden="true" className="h-1 w-10 shrink-0 rounded-full bg-neutral-300" />
        <span>{t("title")}</span>
        <span className="text-xs font-normal text-neutral-500">
          {open ? t("collapse") : t("expand")}
        </span>
      </button>

      <div
        id={bodyId}
        // Hidden only below md — the desktop column is never collapsed.
        className={[
          open ? "block" : "hidden",
          "overflow-y-auto overscroll-contain px-4 pb-6",
          "md:block md:overflow-visible md:px-0 md:pb-0",
        ].join(" ")}
      >
        <div className="space-y-6">{children}</div>
      </div>
    </div>
  );
}
