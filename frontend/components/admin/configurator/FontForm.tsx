"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";

import {
  createFont,
  updateFont,
  type AdminFont,
  type FontUpdateInput,
} from "../../../lib/api/admin-configurator";
import { majorToMinorUnits, minorUnitsToMajor } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";

// Add or edit one `DesignFont` — a family the text tool offers (§5.7) and the render tier shapes
// with (§5.8-6, ADR-001).
//
// **Create and edit are different requests, because a font is metadata over a binary.** Create is
// multipart: the file is judged by its magic bytes rather than its filename (§13.6), stored through
// the `StorageBackend`, and its sha256 recorded — that hash plus the family name *is* the identity
// ADR-001's two-tier guard checks at every tier. Edit is JSON and touches metadata only: a
// replacement binary would be a different face under the same name, so it is a new font rather than
// a PATCH, and the form says so instead of offering a file field that would be ignored.
//
// `supports_arabic` is the §5.7 filter the text tool applies when the customer is typing Arabic.
// It is the shop's claim about the face, not something inferred here — a face without the Arabic
// block would shape as boxes, and the person uploading it is the one who knows.
//
// The licence fee is §4's `font_licensing_surcharge`, typed in **LYD** and sent in dirham — the
// same boundary conversion the vinyl-colour form makes, and the only arithmetic this file does on
// a price (Rule 2). It is the one field here a *quote* reads, which is also why it stays editable
// while the binary does not: a licence is renegotiated without the face changing.

export function FontForm({ font, onDone }: { font?: AdminFont; onDone: () => void }) {
  const t = useTranslations("AdminConfigurator");
  const errorMessage = useApiErrorMessage("AdminConfigurator.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const fileRef = useRef<HTMLInputElement | null>(null);
  const [familyName, setFamilyName] = useState(font?.family_name ?? "");
  const [supportsArabic, setSupportsArabic] = useState(font?.supports_arabic ?? false);
  const [googleFontName, setGoogleFontName] = useState(font?.google_font_name ?? "");
  // String-backed so the field stays controlled and an empty box means "nothing to pay" rather
  // than NaN; converted on submit. Blank on create, so the common unlicensed upload sends 0.
  const [licensingFee, setLicensingFee] = useState(
    font ? String(minorUnitsToMajor(font.licensing_fee)) : "",
  );
  const [isActive, setIsActive] = useState(font?.is_active ?? true);
  // Set only when the create path is submitted with no file chosen, which `required` already
  // prevents in a browser that honours it.
  const [missingFile, setMissingFile] = useState(false);

  // Blank is not missing data here, it is the answer "nothing to pay" — the field is optional
  // because §4 calls the term "optional, usually zero", so an untouched box has to mean 0 rather
  // than `majorToMinorUnits`'s NaN.
  const licensingFeeMinor = () =>
    licensingFee.trim() === "" ? 0 : majorToMinorUnits(licensingFee);

  const mutation = useMutation({
    mutationFn: () => {
      const csrf = csrfToken ?? "";
      if (font) {
        const payload: FontUpdateInput = {
          family_name: familyName.trim(),
          supports_arabic: supportsArabic,
          // "" clears the column rather than storing an empty string, so "not a Google font" has
          // one representation on the row.
          google_font_name: googleFontName.trim() === "" ? null : googleFontName.trim(),
          licensing_fee: licensingFeeMinor(),
          is_active: isActive,
        };
        return updateFont(font.id, payload, csrf);
      }
      const file = fileRef.current?.files?.[0];
      if (!file) {
        setMissingFile(true);
        return Promise.reject(new Error("no font file chosen"));
      }
      return createFont(
        {
          file,
          family_name: familyName.trim(),
          supports_arabic: supportsArabic,
          google_font_name: googleFontName.trim(),
          licensing_fee: licensingFeeMinor(),
        },
        csrf,
      );
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["admin-fonts"] });
      // The editor reads the same families through the public list; drop it too, so a shop font is
      // offered and registered without a reload.
      await queryClient.invalidateQueries({ queryKey: ["configurator-fonts"] });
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
      <h2 className="text-lg font-bold">{font ? t("fonts.editTitle") : t("fonts.createTitle")}</h2>

      {font ? (
        <p className="max-w-prose text-sm text-neutral-600">{t("fonts.binaryFixed")}</p>
      ) : (
        <label className="block">
          <span className="mb-1 block text-sm">{t("fonts.file")}</span>
          <input
            type="file"
            required
            // A hint for the file picker only. What the upload actually is gets decided by the
            // server from the leading bytes (§13.6), so this narrows the dialog and promises
            // nothing.
            accept=".woff2,.woff,.ttf,.otf,font/woff2,font/woff,font/ttf,font/otf"
            ref={fileRef}
            className="w-full rounded border px-3 py-2"
          />
          <span className="mt-1 block text-xs text-neutral-600">{t("fonts.fileHint")}</span>
        </label>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <label className="block">
          <span className="mb-1 block text-sm">{t("fonts.familyName")}</span>
          <input
            type="text"
            dir="ltr"
            required
            maxLength={128}
            value={familyName}
            onChange={(event) => setFamilyName(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
          <span className="mt-1 block text-xs text-neutral-600">{t("fonts.familyNameHint")}</span>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("fonts.googleFontName")}</span>
          <input
            type="text"
            dir="ltr"
            maxLength={128}
            value={googleFontName}
            onChange={(event) => setGoogleFontName(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
          <span className="mt-1 block text-xs text-neutral-600">
            {t("fonts.googleFontNameHint")}
          </span>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm">{t("fonts.licensingFee")}</span>
          <input
            type="number"
            min={0}
            step="0.001"
            value={licensingFee}
            onChange={(event) => setLicensingFee(event.target.value)}
            className="w-full rounded border px-3 py-2"
          />
          <span className="mt-1 block text-xs text-neutral-600">
            {t("fonts.licensingFeeHint")}
          </span>
        </label>
      </div>

      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={supportsArabic}
          onChange={(event) => setSupportsArabic(event.target.checked)}
        />
        <span>{t("fonts.supportsArabic")}</span>
      </label>
      <p className="max-w-prose text-sm text-neutral-600">{t("fonts.supportsArabicHint")}</p>

      {font && (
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
          {t("fonts.fileRequired")}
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
          {mutation.isPending ? t("saving") : font ? t("save") : t("fonts.create")}
        </button>
        <button type="button" onClick={onDone} className="rounded border px-4 py-2">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
