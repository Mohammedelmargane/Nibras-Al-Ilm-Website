"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { addCartDesignItem } from "../../lib/api/cart";
import { createDesign, keepaliveUpdateDesign, updateDesign } from "../../lib/api/designs";
import { createPersonalizationSet, listPersonalizationSets } from "../../lib/api/personalization";
import { sessionQuery } from "../../lib/api/queries";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useConfiguratorStore } from "../../lib/store/configurator";
import { useCanvasController } from "./CanvasControllerContext";
import { Link, useRouter } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";

// Save / resume / add-to-cart controls (SPEC §5.3 / §15). A design is saved through the T6 `/designs`
// API (create-or-update), autosaved every 30 s when dirty, and saved once more on page unload. Add
// to cart saves first (a cart line references a `design_id`) then posts it — the server re-validates
// and re-prices the design (Rule 3/2). All prices are server-computed; nothing here does pricing math.
const AUTOSAVE_INTERVAL_MS = 30_000;

export function DesignActions() {
  const t = useTranslations("Configurator.actions");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("Configurator.errors");
  const controllerRef = useCanvasController();
  const router = useRouter();

  // The storefront guest session supplies the CSRF token every design/cart mutation replays.
  const session = useQuery(sessionQuery());
  const csrf = session.data?.csrf_token ?? null;
  const csrfRef = useRef<string | null>(null);
  csrfRef.current = csrf;

  // Only the enablement inputs are subscribed; save/autosave/unload read the freshest values via
  // `useConfiguratorStore.getState()` so they never close over stale `designId`/`isDirty`/`canvasJson`.
  const selectedStoleId = useConfiguratorStore((state) => state.selectedStoleId);
  const selectedMethod = useConfiguratorStore((state) => state.selectedMethod);
  // §7 item 1: a design is a *master* once it carries at least one marked field, and only then is
  // there anything for a class list to fill in. The keys are the ones the canvas pushed on its
  // one-way sync (T10) — read to decide whether to offer the button, never to build a payload: the
  // server reads the master's fields off its saved canvas (Rule 3/4).
  const fieldKeys = useConfiguratorStore((state) => state.fieldKeys);

  const savingRef = useRef(false);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [added, setAdded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Create-or-update, reading the freshest state (so the timer/unload paths never use stale values).
  // Returns the design id, or null when it can't save yet. Guarded against overlapping saves.
  const doSave = async (): Promise<string | null> => {
    const store = useConfiguratorStore.getState();
    const token = csrfRef.current;
    if (!token || store.selectedStoleId === null || store.selectedMethod === null) return store.designId;
    if (savingRef.current) return store.designId;
    savingRef.current = true;
    try {
      const canvas_json = (store.canvasJson as object | null) ?? {};
      const thumbnail = controllerRef.current?.toThumbnailDataUrl() ?? undefined;
      if (store.designId === null) {
        const created = await createDesign(
          {
            stole_base_id: store.selectedStoleId,
            method: store.selectedMethod,
            canvas_json,
            thumbnail_data_url: thumbnail,
          },
          token,
        );
        store.setDesignId(created.id);
        store.setDirty(false);
        return created.id;
      }
      // The stole and method ride every update, not just the create: a template writes the row
      // before the customer has chosen anything, and the cart reads them off that row (T40).
      await updateDesign(
        store.designId,
        {
          stole_base_id: store.selectedStoleId,
          method: store.selectedMethod,
          canvas_json,
          thumbnail_data_url: thumbnail,
        },
        token,
      );
      store.setDirty(false);
      return store.designId;
    } finally {
      savingRef.current = false;
    }
  };

  // Manual save.
  const onSave = async () => {
    setError(null);
    setSaved(false);
    setBusy(true);
    try {
      const id = await doSave();
      if (id) setSaved(true);
    } catch (saveError) {
      setError(errorMessage(saveError));
    } finally {
      setBusy(false);
    }
  };

  // Add to cart: ensure the design is saved, then post the design line (server re-validates/re-prices).
  const onAddToCart = async () => {
    setError(null);
    setAdded(false);
    setBusy(true);
    try {
      const id = await doSave();
      const token = csrfRef.current;
      if (!id || !token) return;
      await addCartDesignItem(id, 1, token, locale);
      setAdded(true);
    } catch (addError) {
      setError(errorMessage(addError));
    } finally {
      setBusy(false);
    }
  };

  // §7's bulk flow, entered from the editor (phase-6 Q16): save the master, open a class roster
  // against it, and hand the customer its table on its own route. Sixty rows with previews and
  // warnings is a full page of work, and the person filling it in is often not the person who drew
  // the design — which is why it is a route and not another panel in this sheet.
  //
  // The save is the **same** `doSave` the two buttons above use: a set is created from a saved
  // `design_id`, so an unsaved master would have nothing to reference, and a second save path is
  // how the two would drift.
  //
  // **Resolve, then create** (phase-7 T23). `personalizationSetId` short-circuits a second click
  // inside this editor session with no request at all, but it is session memory and a reload clears
  // it — and this click used to go straight to `create`, which always creates. The customer got an
  // empty roster beside the sixty names they had typed, while the class link their graduates were
  // holding still pointed at the first one. So a click with no memory *asks* first.
  //
  // The roster it reopens is the oldest one still open. `entries_open` is false once checkout has
  // frozen the order (`services/checkout.py`), and that is the honest boundary between the two
  // cases: an unordered roster is the table this customer is still filling in, and a frozen one is
  // a class order that is done — a second class from the same master gets a roster of its own
  // rather than landing on names that have already been pressed.
  const onOpenClassList = async () => {
    setError(null);
    setBusy(true);
    try {
      const store = useConfiguratorStore.getState();
      if (store.personalizationSetId !== null) {
        router.push(`/configure/class/${store.personalizationSetId}`);
        return;
      }
      const id = await doSave();
      const token = csrfRef.current;
      if (!id || !token) return;
      const open = (await listPersonalizationSets(id)).find((set) => set.entries_open);
      const setId = open?.id ?? (await createPersonalizationSet(id, token)).id;
      useConfiguratorStore.getState().setPersonalizationSetId(setId);
      router.push(`/configure/class/${setId}`);
    } catch (classListError) {
      setError(errorMessage(classListError));
    } finally {
      setBusy(false);
    }
  };

  // Autosave every 30 s when dirty (§5.3). Reads fresh state inside the tick.
  useEffect(() => {
    const timer = setInterval(() => {
      if (useConfiguratorStore.getState().isDirty && csrfRef.current) {
        void doSave().catch(() => {});
      }
    }, AUTOSAVE_INTERVAL_MS);
    return () => clearInterval(timer);
    // The interval is set up once; the tick reads fresh state via getState()/refs (no stale closure).
  }, []);

  // Unload save (§5.3) — best-effort, survives page teardown via fetch(keepalive). Only updates an
  // already-created design (the timer/button handles the first create).
  useEffect(() => {
    const flush = () => {
      const store = useConfiguratorStore.getState();
      if (
        store.isDirty &&
        store.designId &&
        store.selectedStoleId !== null &&
        store.selectedMethod !== null &&
        csrfRef.current
      ) {
        keepaliveUpdateDesign(
          store.designId,
          {
            stole_base_id: store.selectedStoleId,
            method: store.selectedMethod,
            canvas_json: (store.canvasJson as object) ?? {},
          },
          csrfRef.current,
        );
      }
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") flush();
    };
    window.addEventListener("pagehide", flush);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("pagehide", flush);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  const disabled = busy || session.isPending || selectedStoleId === null || selectedMethod === null;

  return (
    <section aria-labelledby="design-actions-heading" className="space-y-2">
      <h2 id="design-actions-heading" className="text-sm font-medium">
        {t("title")}
      </h2>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={onSave}
          disabled={disabled}
          className="rounded-md border border-neutral-300 px-3 py-2 text-sm disabled:opacity-50"
        >
          {busy ? t("saving") : t("save")}
        </button>
        <button
          type="button"
          onClick={onAddToCart}
          disabled={disabled}
          className="rounded-md border border-neutral-900 px-3 py-2 text-sm disabled:opacity-50"
        >
          {t("addToCart")}
        </button>
        {/* Absent, not disabled, until the design is a master: a design with no marked field has
            no class list to open, and a greyed button would invite the customer to hunt for the
            switch that enables it instead of pointing them at the text tool where the mark is
            made. §7 item 1 — the marking comes first, the roster follows from it. */}
        {fieldKeys.length > 0 && (
          <button
            type="button"
            onClick={onOpenClassList}
            disabled={disabled}
            className="rounded-md border border-neutral-300 px-3 py-2 text-sm disabled:opacity-50"
          >
            {busy ? t("saving") : t("classList")}
          </button>
        )}
      </div>
      {fieldKeys.length > 0 && <p className="text-xs text-neutral-500">{t("classListHint")}</p>}
      {saved && !added && (
        <p role="status" className="text-sm text-green-700">
          {t("saved")}
        </p>
      )}
      {added && (
        <p role="status" className="text-sm text-green-700">
          {t("added")}{" "}
          <Link href="/cart" className="underline">
            {t("viewCart")}
          </Link>
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
    </section>
  );
}
