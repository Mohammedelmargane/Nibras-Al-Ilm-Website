"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { addPersonalizationSetToCart } from "../../lib/api/cart";
import {
  replacePersonalizationRows,
  type ImportPreview,
  type PersonalizationRow,
  type RowsSource,
} from "../../lib/api/personalization";
import {
  cartQuery,
  personalizationRowsQuery,
  personalizationSetQuery,
  sessionQuery,
} from "../../lib/api/queries";
import { formatNumber, numeralSystemForLocale } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useRouter } from "../../i18n/navigation";
import { ImportDropzone } from "./ImportDropzone";
import { RowPreview } from "./RowPreview";
import { RowVerdicts } from "./RowVerdicts";
import type { Locale } from "../../i18n/routing";

// §7 item 2's class table — *"filling an inline editable table"* — and §7 item 3's warnings beside
// it. Its own route (phase-6 Q16), not a panel in the editor: sixty rows with warnings is a full
// page of work, the person doing it is often not the person who drew the design, and the editor's
// bottom sheet has no room for a table on a phone.
//
// **Nothing here decides anything (Rules 2 and 3).**
//
// * No price, and no quantity. A personalised line's quantity *is* the row count and the server
//   derives it (phase-6 Q5); this page never multiplies, never totals, and shows no money at all.
// * No verdict. Whether a name fits, whether the font can draw it, whether a cell is empty — all
//   four `personalization.row_*` codes are the server's, measured with harfbuzz against the
//   master's own panel geometry. The client does not own a cheaper copy of that question.
// * No counting. `row_count`, `flagged_count` and `blocks_checkout` are printed from the response,
//   not derived from the rows on screen, so the header can never disagree with the server about
//   whether this table can be ordered.
// * No field keys. The columns are the set's `fields`, read off the master design (Rule 4).
// * No caps. The row cap and the per-cell cap are `Setting` rows (Q8); over them the write comes
//   back as `personalization.too_many_rows` or `personalization.cell_too_long` and the bar says so.
//
// **A stale verdict is worse than none**, which is the one piece of state that needed a decision.
// The table is editable, and the verdicts describe the table *as the server last measured it*. A
// row the representative has since edited therefore shows "not checked yet" rather than the flag
// that belonged to what used to be in it — the client declining to guess, made visible.
//
// The same rule governs §7 item 3's **preview** (T13), which is why it is offered on a checked row
// and not on any other: a preview draws the row at the fitted size the server solved for the stored
// value, so drawing an edited row would show a name at a size that was measured for what used to be
// there. `RowPreview` renders on its own surface, and this component hands it nothing but a row.
//
// **Two things leave this page (T14), and neither of them is a decision either.** The **class
// link** is the set's own share token pasted onto this browser's origin — §7's "the class
// representative shares a link", opening a name form and never the editor (phase-6 Q11), and
// showing a classmate their own row and no one else's (Q12). **Ordering** posts the set's id to the
// cart and nothing else: no quantity, because a personalised line's quantity is the row count and
// the server derives it (Q5), and no price, because the server computes it (Rule 2). The button is
// offered only when the server's own `blocks_checkout` is false — the table does not decide that
// either, and checkout would refuse the order anyway, naming the row.

// One row as it is edited: field key → value. The shape the API takes, so nothing is converted on
// the way out.
type DraftRow = Record<string, string>;

function blankRow(fields: string[]): DraftRow {
  return Object.fromEntries(fields.map((field) => [field, ""]));
}

function valuesOf(row: PersonalizationRow, fields: string[]): DraftRow {
  return Object.fromEntries(fields.map((field) => [field, row.values[field] ?? ""]));
}

function sameRow(a: DraftRow, b: DraftRow, fields: string[]): boolean {
  return fields.every((field) => (a[field] ?? "") === (b[field] ?? ""));
}

export function ClassTable({ setId }: { setId: string }) {
  const t = useTranslations("Personalization");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const errorMessage = useApiErrorMessage("Personalization.errors");
  const queryClient = useQueryClient();
  const router = useRouter();

  const session = useQuery(sessionQuery());
  const csrf = session.data?.csrf_token ?? null;
  const setQuery = useQuery(personalizationSetQuery(setId));
  const rowsQuery = useQuery(personalizationRowsQuery(setId));

  // The edited copy. `null` means "untouched since the last server answer", so the table re-derives
  // itself from the response instead of an effect copying one into the other — the staleness bug
  // that pattern is famous for, in a component whose whole job is not showing stale server facts.
  const [draft, setDraft] = useState<DraftRow[] | null>(null);
  // A parsed import awaiting review. While this is set, the table shows the *file's* rows and their
  // verdicts and the set is still untouched (Q16).
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  // Which row §7 item 3's preview is drawing, by `row_index`. Cleared whenever what is on screen
  // stops being what the server measured — an edit, a save, an import arriving or being discarded.
  const [previewRow, setPreviewRow] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Whether the class link has just been copied. Purely a confirmation for the person who pressed
  // the button; the clipboard is not readable back, so this is the only way to say it worked.
  const [linkCopied, setLinkCopied] = useState(false);

  const saved = rowsQuery.data;
  const fields = preview?.fields ?? saved?.fields ?? setQuery.data?.fields ?? [];

  // What the server last stored, in edit shape. An empty table still offers one blank row, because
  // "inline editable table" means there is somewhere to start typing.
  const savedRows: DraftRow[] = (saved?.rows ?? []).map((row) => valuesOf(row, fields));
  const baseRows: DraftRow[] =
    savedRows.length > 0 ? savedRows : fields.length > 0 ? [blankRow(fields)] : [];
  const rows = draft ?? baseRows;

  const edit = (next: (current: DraftRow[]) => DraftRow[]) => {
    setError(null);
    setPreviewRow(null);
    setDraft((current) => next(current ?? baseRows));
  };

  const setCell = (index: number, field: string, value: string) =>
    edit((current) =>
      current.map((row, i) => (i === index ? { ...row, [field]: value } : row)),
    );

  const addRow = () => edit((current) => [...current, blankRow(fields)]);
  const removeRow = (index: number) => edit((current) => current.filter((_, i) => i !== index));

  // Pasting a list into a cell fills that column downward, growing the table — the spreadsheet
  // gesture, and the one that turns a rep's copied class list into sixty rows without sixty clicks.
  //
  // The client **only splits lines**. It does not trim a name, judge a blank, cap the count or
  // decide anything about what it split: an empty cell is a `personalization.row_field_empty`
  // verdict the server issues, and a list longer than `personalization.max_rows` is refused by the
  // server with the cap it actually holds (Rule 3/4). Trailing blank lines are dropped because a
  // copied column almost always ends in one; interior blanks are kept, because those are rows the
  // representative still has to fill in and hiding them would hide the warning.
  const pasteColumn = (index: number, field: string, text: string): boolean => {
    const lines = text.split(/\r\n|\r|\n/);
    while (lines.length > 1 && lines[lines.length - 1].trim() === "") lines.pop();
    if (lines.length < 2) return false;
    edit((current) => {
      const next = [...current];
      lines.forEach((line, offset) => {
        const target = index + offset;
        if (target >= next.length) next.push(blankRow(fields));
        next[target] = { ...next[target], [field]: line };
      });
      return next;
    });
    return true;
  };

  const save = useMutation({
    mutationFn: ({ payload, source }: { payload: DraftRow[]; source: RowsSource }) =>
      replacePersonalizationRows(setId, payload, source, csrf ?? ""),
    onSuccess: (result) => {
      // The write answers with the table *and* its fresh verdicts, so the response is seeded
      // straight into the cache rather than invalidated: re-fetching would re-shape every name a
      // second time for an answer already in hand, on a route that is rate-limited for that reason.
      queryClient.setQueryData(personalizationRowsQuery(setId).queryKey, result);
      queryClient.invalidateQueries({ queryKey: personalizationSetQuery(setId).queryKey });
      setDraft(null);
      setPreview(null);
      setPreviewRow(null);
      setError(null);
    },
    onError: (saveError) => setError(errorMessage(saveError)),
  });

  // §7 item 5 — the roster becomes **one** cart line. The set's id is the whole payload; the
  // server resolves the master, derives the quantity from the row count (Q5) and prices the line
  // (Rule 2). On success the cart cache is dropped rather than patched, because the response is a
  // whole re-priced cart and this page has no business holding one.
  const order = useMutation({
    mutationFn: () => addPersonalizationSetToCart(setId, csrf ?? "", locale),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: cartQuery(locale).queryKey });
      // The set stops being editable once a cart line is sold against it, so its own facts change.
      queryClient.invalidateQueries({ queryKey: personalizationSetQuery(setId).queryKey });
      router.push("/cart");
    },
    onError: (orderError) => setError(errorMessage(orderError)),
  });

  if (setQuery.isPending || rowsQuery.isPending) {
    return <p className="text-sm text-neutral-500">{t("loading")}</p>;
  }
  if (setQuery.isError || rowsQuery.isError) {
    return (
      <p role="alert" className="text-sm text-red-600">
        {errorMessage(setQuery.error ?? rowsQuery.error)}
      </p>
    );
  }

  // Which table is on screen, and what it may do. A preview is read-only: it is the file's content
  // being reviewed, and editing it would blur the one line that makes review meaningful.
  const shownRows: DraftRow[] = preview
    ? preview.rows.map((row) => valuesOf(row, fields))
    : rows;
  const verdictRows: PersonalizationRow[] = preview?.rows ?? saved?.rows ?? [];
  const summary = preview ?? saved;
  const editable = preview === null;
  const dirty = draft !== null && !(
    draft.length === baseRows.length &&
    draft.every((row, index) => sameRow(row, baseRows[index], fields))
  );
  const busy = save.isPending || order.isPending || session.isPending;

  const count = (value: number) => formatNumber(value, { locale, numeralSystem });

  // §7's shareable link, on **this** browser's own origin — the address the representative is
  // looking at, so a shop running on a staging host shares a staging link and nothing has to be
  // configured twice. Empty during server render, which is why the block below only appears once
  // the component is in a browser.
  const classLinkUrl =
    typeof window === "undefined" || !setQuery.data
      ? ""
      : `${window.location.origin}/${locale}/class/${encodeURIComponent(setQuery.data.share_token)}`;

  // The row the preview is drawing, resolved out of whichever table is on screen. Looked up by
  // `row_index` rather than held as an object, so a re-fetch cannot leave the preview drawing a
  // stale copy of the row while the table below it shows the new one.
  const shownPreviewRow =
    previewRow === null
      ? null
      : (verdictRows.find((candidate) => candidate.row_index === previewRow) ?? null);

  return (
    <div className="space-y-4">
      {/* The server's own counts, printed. §15 counts exactly these two numbers. */}
      <section aria-labelledby="summary-heading" className="space-y-1">
        <h2 id="summary-heading" className="text-sm font-medium">
          {t("summary.title")}
        </h2>
        <p className="text-sm text-neutral-700">
          {t("summary.rows", { count: count(summary?.row_count ?? 0) })}
          {" · "}
          {t("summary.flagged", { count: count(summary?.flagged_count ?? 0) })}
        </p>
        {summary?.blocks_checkout && (
          <p role="alert" className="text-sm text-red-700">
            {t("summary.blocked")}
          </p>
        )}
      </section>

      {/* §7's shareable link. The token is the **set's** own, never the master design's (Q11): this
          address opens a name form, while a design's share token opens the editor on the whole
          design. Read-only input rather than a bare line of text so the address can be selected and
          copied on a phone where the copy button may be refused by the browser. */}
      {classLinkUrl !== "" && (
        <section aria-labelledby="class-link-heading" className="space-y-2 rounded-md border p-3">
          <h2 id="class-link-heading" className="text-sm font-medium">
            {t("share.title")}
          </h2>
          <p className="text-xs text-neutral-600">{t("share.hint")}</p>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              readOnly
              dir="ltr"
              value={classLinkUrl}
              aria-label={t("share.title")}
              onFocus={(event) => event.currentTarget.select()}
              className="min-w-64 flex-1 rounded border px-2 py-1 text-xs"
            />
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard
                  ?.writeText(classLinkUrl)
                  .then(() => setLinkCopied(true))
                  .catch(() => setLinkCopied(false));
              }}
              className="rounded-md border border-neutral-300 px-3 py-2 text-sm"
            >
              {t("share.copy")}
            </button>
            {linkCopied && (
              <span role="status" className="text-xs text-green-700">
                {t("share.copied")}
              </span>
            )}
          </div>
        </section>
      )}

      {preview && (
        <section aria-labelledby="review-heading" className="space-y-2 rounded-md border p-3">
          <h2 id="review-heading" className="text-sm font-medium">
            {t("import.reviewTitle")}
          </h2>
          {/* Q16: the file has been read and measured, and the set has not changed. Nothing is
              stored until this bar is answered. */}
          <p className="text-xs text-neutral-600">
            {t("import.reviewHint", { format: preview.source_format })}
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                save.mutate({
                  payload: preview.rows.map((row) => valuesOf(row, fields)),
                  source: "import",
                })
              }
              className="rounded-md border border-neutral-900 px-3 py-2 text-sm disabled:opacity-50"
            >
              {busy ? t("saving") : t("import.commit")}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setPreview(null);
                setPreviewRow(null);
              }}
              className="rounded-md border border-neutral-300 px-3 py-2 text-sm disabled:opacity-50"
            >
              {t("import.discard")}
            </button>
          </div>
        </section>
      )}

      {/* Wide content scrolls inside its own box so the page body never scrolls sideways — the
          table has to be usable at 393 px (§14), where a name column and a warnings column is
          already most of the screen. */}
      <div className="overflow-x-auto">
        <table className="w-full min-w-full text-sm">
          <caption className="sr-only">{t("tableCaption")}</caption>
          <thead>
            <tr className="border-b">
              <th scope="col" className="w-12 py-1 text-start">
                {t("columns.index")}
              </th>
              {fields.map((field) => (
                // The field key is an identifier, not prose — lowercase ASCII by construction — so
                // it renders `dir="ltr"` in both locales, exactly as the editor's field chip does.
                <th key={field} scope="col" dir="ltr" className="py-1 text-start">
                  {field}
                </th>
              ))}
              <th scope="col" className="py-1 text-start">
                {t("columns.warnings")}
              </th>
              {/* Present in both modes: the actions cell carries the §7 item 3 preview, which a
                  representative reviewing an imported file wants as much as one typing names. */}
              <th scope="col" className="py-1 text-start">
                {t("columns.actions")}
              </th>
            </tr>
          </thead>
          <tbody>
            {shownRows.map((row, index) => {
              const stored = verdictRows[index];
              // The verdict belongs to what the server measured. An edited or brand-new row is
              // "not checked yet" — never the flag that described what used to be here.
              const checked =
                stored !== undefined &&
                (preview !== null ||
                  (index < savedRows.length && sameRow(row, savedRows[index], fields)));
              return (
                <tr key={index} className="border-b align-top">
                  <td className="py-1 text-neutral-500">{count(index + 1)}</td>
                  {fields.map((field) => (
                    <td key={field} className="py-1 pe-2">
                      {editable ? (
                        <input
                          type="text"
                          // Names are Arabic here and a year or a department may not be, so the
                          // cell follows its own content rather than the page.
                          dir="auto"
                          value={row[field] ?? ""}
                          aria-label={t("cellLabel", { field, row: count(index + 1) })}
                          onChange={(event) => setCell(index, field, event.target.value)}
                          onPaste={(event) => {
                            if (pasteColumn(index, field, event.clipboardData.getData("text/plain"))) {
                              event.preventDefault();
                            }
                          }}
                          className="w-full min-w-32 rounded border px-2 py-1"
                        />
                      ) : (
                        <span dir="auto">{row[field] ?? ""}</span>
                      )}
                    </td>
                  ))}
                  <td className="py-1">
                    {checked ? (
                      <RowVerdicts issues={stored.issues} />
                    ) : (
                      <span className="text-xs text-neutral-500">{t("rowUnchecked")}</span>
                    )}
                  </td>
                  <td className="space-y-1 py-1">
                    {/* Offered only on a checked row: the preview draws the name at the fitted size
                        the **server** solved for the stored value, so an edited row has no size to
                        draw at that means anything (the rule the warnings column already keeps). */}
                    {checked && (
                      <button
                        type="button"
                        onClick={() =>
                          setPreviewRow((current) =>
                            current === stored.row_index ? null : stored.row_index,
                          )
                        }
                        aria-pressed={previewRow === stored.row_index}
                        className="rounded border border-neutral-400 px-2 py-1 text-xs"
                      >
                        {t("preview.open")}
                      </button>
                    )}
                    {editable && (
                      <button
                        type="button"
                        onClick={() => removeRow(index)}
                        className="block rounded border border-red-600 px-2 py-1 text-xs text-red-600"
                      >
                        {t("removeRow")}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {editable && (
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={addRow}
            className="rounded-md border border-neutral-300 px-3 py-2 text-sm"
          >
            {t("addRow")}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => save.mutate({ payload: rows, source: "inline" })}
            className="rounded-md border border-neutral-900 px-3 py-2 text-sm disabled:opacity-50"
          >
            {busy ? t("saving") : t("save")}
          </button>
          {dirty && <span className="text-xs text-amber-700">{t("unsaved")}</span>}
          {!dirty && save.isSuccess && (
            <span role="status" className="text-xs text-green-700">
              {t("saved")}
            </span>
          )}
        </div>
      )}

      {/* §7 item 5 — one line in the cart for the whole class. Offered only on a saved table the
          server has measured and not blocked: an unsaved edit has no verdict, and a blocked row
          would be refused at checkout by row number anyway (§13.1). The count in the label is the
          server's `row_count`, so the button says exactly what the cart line will. */}
      {editable && (saved?.row_count ?? 0) > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-t pt-3">
          <button
            type="button"
            disabled={busy || dirty || (saved?.blocks_checkout ?? false)}
            onClick={() => order.mutate()}
            className="rounded-md bg-neutral-900 px-4 py-2 text-sm text-white disabled:opacity-50"
          >
            {order.isPending
              ? t("order.adding")
              : t("order.add", { count: count(saved?.row_count ?? 0) })}
          </button>
          {dirty && <span className="text-xs text-amber-700">{t("order.saveFirst")}</span>}
        </div>
      )}

      {/* §7 item 3's preview, under the table it belongs to and drawn on its own surface. The
          master's id comes off the set — this component never reads a canvas itself. */}
      {shownPreviewRow && setQuery.data && (
        <RowPreview
          masterDesignId={setQuery.data.master_design_id}
          row={shownPreviewRow}
          onClose={() => setPreviewRow(null)}
        />
      )}

      <p className="text-xs text-neutral-500">{t("pasteHint")}</p>

      <ImportDropzone
        setId={setId}
        onPreview={(imported) => {
          // The rows on screen are about to become the file's; a preview of one of the set's own
          // rows would be drawing something no longer in front of the representative.
          setPreviewRow(null);
          setPreview(imported);
        }}
        disabled={busy}
      />

      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
    </div>
  );
}
