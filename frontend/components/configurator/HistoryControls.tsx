"use client";

import { useEffect } from "react";
import { useTranslations } from "next-intl";

import { useConfiguratorStore } from "../../lib/store/configurator";
import { useCanvasController } from "./CanvasControllerContext";

// Undo / redo (SPEC §5.3). The stack itself is `lib/canvas/history`, owned by `StoleCanvas`; this
// is only its two buttons and its keyboard shortcuts. Both go through the imperative
// `CanvasController` from event handlers — a user action, never a reactive store→Fabric effect
// (Rule 6). The only thing flowing the other way is `history.canUndo/canRedo`, which the canvas
// pushes into the store after every capture and every restore.
//
// The section lives in the toolbar column, which mirrors under RTL while the canvas does not (§12);
// the layout below is logical-only, so there is nothing here to flip by hand.
export function HistoryControls() {
  const t = useTranslations("Configurator.history");
  const controllerRef = useCanvasController();
  const canUndo = useConfiguratorStore((state) => state.history.canUndo);
  const canRedo = useConfiguratorStore((state) => state.history.canRedo);

  // Ctrl/⌘+Z and Ctrl/⌘+Shift+Z (plus Ctrl+Y, which is what Windows users reach for). Bound to the
  // window rather than to the canvas element, because the customer's hands are as likely to be on
  // a toolbar control as on the drawing when they want to take an edit back.
  //
  // **Skipped while the caret is in a field**, and that is the point rather than a nicety: Fabric
  // edits a textbox through a hidden `<textarea>`, so ignoring the shortcut there is what leaves
  // the browser's own character-level undo in charge mid-typing. Undoing the whole canvas because
  // someone wanted the last three letters back would be the more surprising behaviour by far.
  useEffect(() => {
    const isTyping = (target: EventTarget | null) => {
      if (!(target instanceof HTMLElement)) return false;
      const tag = target.tagName;
      return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      if (isTyping(event.target)) return;
      const key = event.key.toLowerCase();
      if (key === "z") {
        event.preventDefault();
        if (event.shiftKey) controllerRef.current?.redo();
        else controllerRef.current?.undo();
      } else if (key === "y") {
        event.preventDefault();
        controllerRef.current?.redo();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [controllerRef]);

  return (
    <section aria-labelledby="history-heading" className="space-y-2">
      <h2 id="history-heading" className="text-sm font-medium">
        {t("title")}
      </h2>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => controllerRef.current?.undo()}
          disabled={!canUndo}
          className="rounded-md border border-neutral-300 px-3 py-2 text-sm disabled:opacity-50"
        >
          {t("undo")}
        </button>
        <button
          type="button"
          onClick={() => controllerRef.current?.redo()}
          disabled={!canRedo}
          className="rounded-md border border-neutral-300 px-3 py-2 text-sm disabled:opacity-50"
        >
          {t("redo")}
        </button>
      </div>
      <p className="text-xs text-neutral-500">{t("shortcutHint")}</p>
    </section>
  );
}
