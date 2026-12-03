"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { printMethodSchema, type PrintMethod } from "../../lib/api/configurator";
import { configQuery, stolesQuery } from "../../lib/api/queries";
import { useConfiguratorStore } from "../../lib/store/configurator";
import { useCanvasController } from "./CanvasControllerContext";
import type { Locale } from "../../i18n/routing";

// The two print methods are a structural enum (Q10 — the *data-driven* gate is a stole's
// `allowed_methods`, evaluated below). Deriving the list from the schema avoids a literal.
const METHODS = printMethodSchema.options;

// Method selector + the §5.1 rule engine. `availableMethods = stole.allowed_methods`: a method not
// in that list renders disabled with the Setting-sourced bilingual tooltip (Q9). When a stole change
// leaves the current method invalid, auto-select the first available one and surface a non-blocking
// toast (only when a previously-valid method was dropped — not on the initial pick).
export function MethodSelector() {
  const t = useTranslations("Configurator");
  const locale = useLocale() as Locale;
  const stoles = useQuery(stolesQuery(locale));
  const config = useQuery(configQuery(locale));
  const selectedStoleId = useConfiguratorStore((state) => state.selectedStoleId);
  const selectedMethod = useConfiguratorStore((state) => state.selectedMethod);
  const selectMethod = useConfiguratorStore((state) => state.selectMethod);
  const controllerRef = useCanvasController();

  // Changing the method invalidates the §5.3 undo stack (phase-5 Q13): the recorded states were
  // drawn under the old method's rules, so restoring one after a switch to vinyl would resurrect
  // objects in colours the method forbids — and the canvas is not remounted by a method change, so
  // nothing else would clear it. Both places the method can change go through here.
  //
  // A *style* change needs no equivalent: it remounts the canvas, and the stack lives with the
  // canvas instance. A *colour* change deliberately clears nothing — it changes no platen and
  // invalidates no snapshot, and the design itself survives it by design.
  const changeMethod = (method: PrintMethod) => {
    selectMethod(method);
    controllerRef.current?.clearHistory();
  };
  // Held in a ref so the auto-switch effect below can call it without taking a function that is
  // re-created every render as a dependency.
  const changeMethodRef = useRef(changeMethod);
  changeMethodRef.current = changeMethod;

  // `allowed_methods` is a property of the fabric, not of the cut, so it is read off the colour
  // the resolved pair names (§5.1).
  const pair = stoles.data?.stoles.find((candidate) => candidate.id === selectedStoleId);
  const stole = stoles.data?.colours.find((candidate) => candidate.id === pair?.colour_id);
  const allowed = stole?.allowed_methods ?? [];
  const allowedKey = allowed.join("|");
  const reasons = config.data?.method_disabled_reasons ?? {};

  const [switchedTo, setSwitchedTo] = useState<PrintMethod | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (selectedStoleId === null || allowedKey === "") return;
    const methods = allowedKey.split("|");
    if (selectedMethod && methods.includes(selectedMethod)) return;
    const first = METHODS.find((method) => methods.includes(method));
    if (!first || first === selectedMethod) return;
    const droppedValid = selectedMethod !== null;
    changeMethodRef.current(first);
    if (droppedValid) {
      setSwitchedTo(first);
      if (toastTimer.current) clearTimeout(toastTimer.current);
      toastTimer.current = setTimeout(() => setSwitchedTo(null), 6000);
    }
  }, [selectedStoleId, allowedKey, selectedMethod]);

  useEffect(
    () => () => {
      if (toastTimer.current) clearTimeout(toastTimer.current);
    },
    [],
  );

  if (!stole) return null;

  return (
    <section aria-labelledby="method-heading" className="space-y-2">
      <h2 id="method-heading" className="text-sm font-medium">
        {t("methodSelector.title")}
      </h2>
      <div className="flex gap-2">
        {METHODS.map((method) => {
          const enabled = allowed.includes(method);
          const selected = method === selectedMethod;
          return (
            <button
              key={method}
              type="button"
              disabled={!enabled}
              aria-disabled={!enabled}
              aria-pressed={selected}
              title={!enabled ? reasons[method] : undefined}
              onClick={() => enabled && changeMethod(method)}
              className={`rounded-md border px-3 py-2 text-sm ${
                selected ? "border-neutral-900 ring-2 ring-neutral-900" : "border-neutral-300"
              } ${enabled ? "" : "cursor-not-allowed opacity-50"}`}
            >
              {t(`method.${method}`)}
            </button>
          );
        })}
      </div>
      {switchedTo && (
        <p role="status" aria-live="polite" className="text-sm text-amber-700">
          {t("methodSwitched", { method: t(`method.${switchedTo}`) })}
        </p>
      )}
    </section>
  );
}
