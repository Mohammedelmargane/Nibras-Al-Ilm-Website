"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";

import {
  createClipArt,
  updateClipArt,
  type AdminClipArt,
  type ClipArtUpdateInput,
} from "../../../lib/api/admin-configurator";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";

// Add or edit one `ClipArt` mark — the §5.7 library the customer searches, inserts from and
// recolours.
//
// **Create and edit are different requests, and for a sharper reason than the font form's.** An SVG
// is an executable document, so the upload is not stored: `core/svgclipart` reduces it to closed
// contours in millimetres and the document is *discarded*, leaving the row holding geometry rather
// than a file. Create is therefore multipart; edit is JSON over the three fields that are not
// derived from that geometry. There is no "replace the artwork" — a different drawing is a
// different mark, and the form says so rather than offering a file field that would be ignored.
//
// The upload is judged by its contents, never its filename (§13.6), and a refusal comes back as its
// own code — text that was not converted to outlines, a gradient that was not flattened, a path too
// complex to cut. `useApiErrorMessage` turns each into a sentence naming what to fix, which is what
// §13.1's "reject with a specific error" is worth at the last step.

export function ClipArtForm({ mark, onDone }: { mark?: AdminClipArt; onDone: () => void }) {
  const t = useTranslations("AdminConfigurator");
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const fileRef = useRef<HTMLInputElement | null>(null);
  const [nameAr, setNameAr] = useState(mark?.name_ar ?? "");
  const [nameEn, setNameEn] = useState(mark?.name_en ?? "");
  const [category, setCategory] = useState(mark?.category ?? "");
  const [isActive, setIsActive] = useState(mark?.is_active ?? true);
  // Set only when the create path is submitted with no file chosen, which `required` already
  // prevents in a browser that honours it.
  const [missingFile, setMissingFile] = useState(false);

  const mutation = useMutation({
    mutationFn: () => {
      const csrf = csrfToken ?? "";
      if (mark) {
        const payload: ClipArtUpdateInput = {
          name_ar: nameAr.trim(),
          name_en: nameEn.trim(),
          category: category.trim(),
          is_active: isActive,
        };
        return updateClipArt(mark.id, payload, csrf);
      }
      const file = fileRef.current?.files?.[0];
      if (!file) {
        setMissingFile(true);
        return Promise.reject(new Error("no clip-art file chosen"));
      }
      return createClipArt(
        {
          file,
          name_ar: nameAr.trim(),
          name_en: nameEn.trim(),
          category: category.trim(),
        },
        csrf,
      );
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-clip-art"] });
      // The editor's picker reads the same marks through the public search, whose key carries the
      // locale, the search term and the category — so drop the whole prefix rather than one entry:
      // a new mark belongs in every one of them that would have matched it.
      await queryClient.invalidateQueries({ queryKey: ["configurator-clip-art"] });
      onDone();
    },
  });

  return (
    <form
      className="space-y-4 rounded border p-4"
      onSubmit={(event) => {
        event.preventDefault();
        setMissingFile(false);
        mutation.mutate();
      }}
    >
      <h2 className="text-lg font-bold">
        {mark ? t("clipArt.editTitle") : t("clipArt.createTitle")}
      </h2>

      {mark ? (
        <p className="max-w-prose text-sm text-neutral-600">{t("clipArt.artworkFixed")}</p>
      ) : (
        <label className="block">
          <span className="mb-1 block text-sm">{t("clipArt.file")}</span>
          <input
            type="file"
            required
            // A hint for the file picker only. What the upload actually is gets decided by the
            // server from its contents (§13.6), so this narrows the dialog and promises nothing.
            accept=".svg,image/svg+xml"
            ref={fileRef}
            className="w-full rounded border px-3 py-2"
          />
          <span className="mt-1 block text-xs text-neutral-600">{t("clipArt.fileHint")}</span>
        </label>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-sm">{t("nameAr")}</span>
          <input
            type="text"
            dir="rtl"
            required
            maxLength={255}
            value={nameAr}
            onChange={(event) => setNameAr(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("nameEn")}</span>
          <input
            type="text"
            dir="ltr"
            required
            maxLength={255}
            value={nameEn}
            onChange={(event) => setNameEn(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
        </label>
      </div>

      <label className="block">
        <span className="mb-1 block text-sm">{t("clipArt.category")}</span>
        <input
          type="text"
          required
          maxLength={64}
          value={category}
          onChange={(event) => setCategory(event.target.value)}
          className="w-full rounded border px-3 py-2"
        />
        <span className="mt-1 block text-xs text-neutral-600">{t("clipArt.categoryHint")}</span>
      </label>

      {mark && (
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={isActive}
            onChange={(event) => setIsActive(event.target.checked)}
          />
          <span>{t("isActive")}</span>
        </label>
      )}

      {missingFile && (
        <p className="text-sm text-red-600" role="alert">
          {t("clipArt.fileRequired")}
        </p>
      )}
      {mutation.isError && !missingFile && (
        <p className="text-sm text-red-600" role="alert">
          {errorMessage(mutation.error)}
        </p>
      )}

      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={mutation.isPending}
          className="rounded bg-black px-4 py-2 text-white"
        >
          {mutation.isPending ? t("saving") : mark ? t("save") : t("clipArt.create")}
        </button>
        <button type="button" onClick={onDone} className="rounded border px-4 py-2">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
