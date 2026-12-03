"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";

import { importPersonalizationRows, type ImportPreview } from "../../lib/api/personalization";
import { sessionQuery } from "../../lib/api/queries";
import { ApiError } from "../../lib/api/client";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";

// §7 item 2's other way in: *"uploading a CSV/XLSX"*. A class representative in Libya sends
// whatever the phone's spreadsheet app exported, so both formats are accepted (phase-6 Q7).
//
// **The file is never read in the browser.** Not one byte is parsed here: the upload goes straight
// to `POST /personalization-sets/{id}/import`, which decides the format by the leading bytes and
// never by the filename or the declared type (§13.6) — a `.csv` that is really a workbook is read
// as XLSX and says so. The `accept` attribute below is therefore a *file-picker hint only*, and it
// is not a check; a client-side check would be an affordance mistaken for a defence (Rule 3).
//
// **Nothing is committed.** The response is a parsed, measured table handed **up** for review
// (phase-6 Q16) — the representative sees which names will not fit before choosing to keep them,
// and the set is untouched until they do. That is the whole reason import is two steps.

// Extensions offered in the file picker. A convenience for the person choosing the file, with no
// authority over what is accepted: the server sniffs the bytes.
const PICKER_HINT = ".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

export function ImportDropzone({
  setId,
  onPreview,
  disabled = false,
}: {
  setId: string;
  onPreview: (preview: ImportPreview) => void;
  disabled?: boolean;
}) {
  const t = useTranslations("Personalization.import");
  const errorMessage = useApiErrorMessage("Personalization.errors");
  const inputRef = useRef<HTMLInputElement | null>(null);

  const session = useQuery(sessionQuery());
  const csrf = session.data?.csrf_token ?? null;

  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (file: File) => {
    setError(null);
    setBusy(true);
    try {
      if (!csrf) return;
      onPreview(await importPersonalizationRows(setId, file, csrf));
    } catch (importError) {
      setError(locate(importError, errorMessage(importError)));
    } finally {
      setBusy(false);
      // Let the same file be chosen again after a refusal — without this the input's value is
      // unchanged and `change` never fires, so a representative who fixes their spreadsheet and
      // re-picks it appears to have clicked a dead control.
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  // The parser locates its refusals — `row` and `column` ride along on the error detail — because
  // "row 34, column `name`" is what lets someone fix a file and "the file could not be read" sends
  // them back to the shop (§13.1). The code's own sentence still leads; the location is appended.
  const locate = (importError: unknown, message: string): string => {
    if (!(importError instanceof ApiError) || importError.detail === null) return message;
    const row = importError.detail.row;
    const column = importError.detail.column;
    if (typeof row === "number" && typeof column === "string") {
      return `${message} ${t("atRowColumn", { row: String(row), column })}`;
    }
    if (typeof row === "number") return `${message} ${t("atRow", { row: String(row) })}`;
    if (typeof column === "string") return `${message} ${t("atColumn", { column })}`;
    return message;
  };

  const busyOrDisabled = busy || disabled || session.isPending;

  return (
    <section aria-labelledby="import-heading" className="space-y-2">
      <h2 id="import-heading" className="text-sm font-medium">
        {t("title")}
      </h2>
      <p className="text-xs text-neutral-500">{t("hint")}</p>

      <div
        onDragOver={(event) => {
          event.preventDefault();
          if (!busyOrDisabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          const file = event.dataTransfer.files[0];
          if (file && !busyOrDisabled) void submit(file);
        }}
        className={`rounded-md border border-dashed p-4 text-center ${
          dragging ? "border-neutral-900 bg-neutral-50" : "border-neutral-300"
        }`}
      >
        <label className="block text-sm">
          <span className="mb-2 block">{busy ? t("reading") : t("choose")}</span>
          <input
            ref={inputRef}
            type="file"
            accept={PICKER_HINT}
            disabled={busyOrDisabled}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void submit(file);
            }}
            className="mx-auto block text-sm disabled:opacity-50"
          />
        </label>
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
    </section>
  );
}
