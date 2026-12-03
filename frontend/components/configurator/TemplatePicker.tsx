"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { printMethodSchema } from "../../lib/api/configurator";
import type { DesignTemplate } from "../../lib/api/configurator";
import { createDesignFromTemplate } from "../../lib/api/designs";
import { sessionQuery, stolesQuery, templatesQuery } from "../../lib/api/queries";
import { pairOfStole } from "../../lib/configurator/catalogue";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useConfiguratorStore } from "../../lib/store/configurator";
import type { Locale } from "../../i18n/routing";
import { useCanvasController } from "./CanvasControllerContext";

// The pre-built design library (SPEC §5.7 — "the fastest path to conversion for customers who
// don't want to design from scratch"). Lazy-loaded (a dynamic import in ConfiguratorView) so its
// chunk stays out of the initial /configure bundle (§14), and mounted *above* the stole pickers,
// because a template is where a customer starts rather than something they apply to a stole they
// already chose.
//
// **The template wins** (product owner, 2026-08-29). Loading one switches the style, the colour and
// the method to the ones it was authored on, so the whole library is browsable at any time instead
// of being filtered down to whatever the customer happened to click first. Work already on the
// canvas is named and confirmed away first, on the same terms as a style switch.
//
// **The canvas is copied server-side** (Rule 3): this posts a template *id*, and the server reads
// that row's stole, method and geometry, writes a new `Design` this session owns and re-validates
// it exactly like any other save. The picker never handles design data — it hands the returned
// canvas to Fabric through the imperative controller (Rule 6, an event handler, never an effect)
// and lets the canvas re-sync and re-quote itself.
export function TemplatePicker() {
  const t = useTranslations("Configurator.templates");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("Configurator.errors");
  const controllerRef = useCanvasController();

  // The storefront guest session supplies the CSRF token the create replays (§13.7).
  const session = useQuery(sessionQuery());
  const stoles = useQuery(stolesQuery(locale));

  const [category, setCategory] = useState<string | null>(null);
  // The template the customer clicked while a design exists, held until they answer the warning.
  const [pending, setPending] = useState<DesignTemplate | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const templates = useQuery(templatesQuery({ locale, category: category ?? undefined }));

  const load = async (template: DesignTemplate) => {
    const csrf = session.data?.csrf_token;
    const catalogue = stoles.data;
    // The catalogue is what turns the design's `stole_base_id` back into the two picker halves, so
    // there is nothing sensible to do before it arrives — the buttons are disabled until then.
    if (!csrf || !catalogue) return;
    setError(null);
    setBusy(true);
    try {
      const design = await createDesignFromTemplate(template.id, csrf);
      const store = useConfiguratorStore.getState();
      const canvas = design.canvas_json;
      // A design names only the pair's id, so both halves are restored from the catalogue — the
      // same restore `ColourPicker` performs on resume. Setting them explicitly matters: that
      // component re-derives `selectedStoleId` from (style, colour), so leaving them alone would
      // silently move the loaded design onto whatever stole was selected before.
      //
      // The pair is always found in practice: the list only offers templates on an active stole
      // and the create re-checks that, so a design that came back names a stole the catalogue has.
      const pair = pairOfStole(catalogue, design.stole_base_id);

      if (!pair || pair.styleId !== store.selectedStyleId) {
        // A different cut is a different drawing surface, so the canvas remounts (ConfiguratorCanvas
        // keys it on the style). Stage the design first: the outgoing canvas's own
        // `stageDesignForRemount` stands down when a resume is already staged, so this wins over the
        // work being replaced — which is exactly what the customer just confirmed.
        store.setPendingResume(canvas);
        if (pair) {
          store.selectStyle(pair.styleId);
          store.selectColour(pair.colourId);
        }
      } else if (controllerRef.current) {
        // Same cut, so nothing remounts — load it into the live canvas in place.
        store.selectColour(pair.colourId);
        controllerRef.current.loadDesign(canvas);
      } else {
        // Same cut, but no canvas yet: the customer picked a template as their first action, so
        // the stole is only being resolved now. Stage it for the mount, like a resume.
        store.setPendingResume(canvas);
        store.selectColour(pair.colourId);
      }

      store.resolveStole(design.stole_base_id);
      const parsedMethod = printMethodSchema.safeParse(design.method);
      store.selectMethod(parsedMethod.success ? parsedMethod.data : null);
      store.setDesignId(design.id);
      // The row was written by the server and matches the canvas exactly, so there is nothing to
      // save until the customer edits it.
      store.setDirty(false);
    } catch (loadError) {
      setError(errorMessage(loadError));
    } finally {
      setBusy(false);
      setPending(null);
    }
  };

  const onPick = (template: DesignTemplate) => {
    const objects = (useConfiguratorStore.getState().canvasJson as { objects?: unknown[] } | null)
      ?.objects;
    // Nothing drawn yet — nothing to warn about, so loading is immediate.
    if (!objects || objects.length === 0) {
      void load(template);
      return;
    }
    setPending(template);
  };

  return (
    <section aria-labelledby="template-picker-heading" className="space-y-3">
      <h2 id="template-picker-heading" className="text-sm font-medium">
        {t("title")}
      </h2>

      {templates.data && templates.data.categories.length > 1 && (
        <div className="flex flex-wrap gap-1">
          <button
            type="button"
            aria-pressed={category === null}
            onClick={() => setCategory(null)}
            className={`rounded-full border px-2 py-1 text-xs ${
              category === null ? "border-neutral-900 ring-2 ring-neutral-900" : "border-neutral-300"
            }`}
          >
            {t("allCategories")}
          </button>
          {templates.data.categories.map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={category === name}
              onClick={() => setCategory(name)}
              className={`rounded-full border px-2 py-1 text-xs ${
                category === name
                  ? "border-neutral-900 ring-2 ring-neutral-900"
                  : "border-neutral-300"
              }`}
            >
              {name}
            </button>
          ))}
        </div>
      )}

      {templates.isPending ? (
        <p className="text-sm text-neutral-500">{t("loading")}</p>
      ) : templates.isError ? (
        <p role="alert" className="text-sm text-red-600">
          {t("error")}
        </p>
      ) : templates.data.items.length === 0 ? (
        <p className="text-sm text-neutral-500">{t("empty")}</p>
      ) : (
        <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {templates.data.items.map((template) => (
            <li key={template.id}>
              <button
                type="button"
                disabled={busy || session.isPending || stoles.isPending}
                onClick={() => onPick(template)}
                aria-label={t("loadLabel", { name: template.name })}
                title={template.name}
                className="flex w-full flex-col items-stretch gap-1 rounded-md border border-neutral-300 p-2 text-start hover:border-neutral-900 disabled:opacity-50"
              >
                {/* Plain <img>: a template thumbnail is an absolute storage URL, like a catalogue
                    image; next/image domain config is deferred to Phase 7 (§14). */}
                {template.thumbnail_url ? (
                  <img
                    src={template.thumbnail_url}
                    alt=""
                    className="h-20 w-full rounded bg-neutral-100 object-contain"
                  />
                ) : (
                  // No artwork yet: a named tile, not a fake preview. Real template thumbnails are
                  // a shop deliverable, and inventing one here would misrepresent the product.
                  <span
                    aria-hidden
                    className="flex h-20 w-full items-center justify-center rounded bg-neutral-100 text-center text-xs text-neutral-500"
                  >
                    {template.name}
                  </span>
                )}
                <span className="line-clamp-1 text-xs">{template.name}</span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {/* Loading a template replaces the customer's work and moves them to the template's stole, so
          it is never silent once there is something to lose — the same alertdialog the style
          switch uses. */}
      {pending !== null && (
        <div
          role="alertdialog"
          aria-labelledby="template-replace-heading"
          className="space-y-2 rounded-md border border-amber-400 bg-amber-50 p-3 text-sm"
        >
          <p id="template-replace-heading" className="font-medium">
            {t("replaceWarning", { name: pending.name })}
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void load(pending)}
              className="rounded-md border border-neutral-900 px-3 py-1.5 font-medium disabled:opacity-50"
            >
              {busy ? t("loadingTemplate") : t("replaceConfirm")}
            </button>
            <button
              type="button"
              onClick={() => setPending(null)}
              className="rounded-md border border-neutral-300 px-3 py-1.5"
            >
              {t("replaceCancel")}
            </button>
          </div>
        </div>
      )}

      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
    </section>
  );
}
