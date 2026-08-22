"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { addCartDesignItem } from "../../lib/api/cart";
import { createDesign, keepaliveUpdateDesign, updateDesign } from "../../lib/api/designs";
import { sessionQuery } from "../../lib/api/queries";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useConfiguratorStore } from "../../lib/store/configurator";
import { useCanvasController } from "./CanvasControllerContext";
import { Link } from "../../i18n/navigation";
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

  // The storefront guest session supplies the CSRF token every design/cart mutation replays.
  const session = useQuery(sessionQuery());
  const csrf = session.data?.csrf_token ?? null;
  const csrfRef = useRef<string | null>(null);
  csrfRef.current = csrf;

  // Only the enablement inputs are subscribed; save/autosave/unload read the freshest values via
  // `useConfiguratorStore.getState()` so they never close over stale `designId`/`isDirty`/`canvasJson`.
  const selectedStoleId = useConfiguratorStore((state) => state.selectedStoleId);
  const selectedMethod = useConfiguratorStore((state) => state.selectedMethod);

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
      await updateDesign(store.designId, { canvas_json, thumbnail_data_url: thumbnail }, token);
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
      if (store.isDirty && store.designId && csrfRef.current) {
        keepaliveUpdateDesign(store.designId, { canvas_json: (store.canvasJson as object) ?? {} }, csrfRef.current);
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
      </div>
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
