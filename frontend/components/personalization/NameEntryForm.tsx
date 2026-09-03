"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { submitClassEntry } from "../../lib/api/class-link";
import type { ClassEntry } from "../../lib/api/class-link";
import { classLinkQuery } from "../../lib/api/queries";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { RowVerdicts } from "./RowVerdicts";
import type { Locale } from "../../i18n/routing";

// §7's *"shareable design link — classmates enter their own names into a form and the entries
// collect into the set automatically"*, in a browser (Phase-6 T14).
//
// **The page a graduate opens is a form and nothing else.** It runs outside the `(shop)` route
// group, so it carries no site header, no cart and no way into the storefront; it needs no session
// and no login (§13.8), because the set's own share token in the URL is the whole credential
// (phase-6 Q11). Mobile-first (§14): a single column, full-width controls, and no layout that
// depends on a wide viewport — this link arrives in a message and is opened on a phone.
//
// **It shows one person's own row and no one else's (phase-6 Q12).** Not by filtering: the public
// endpoints simply do not return a roster, a row count or a set id, so there is nothing here to
// leak. A class list is personal data and this link is freely forwardable.
//
// **One shot (phase-6 Q13).** A successful submission replaces the form rather than resetting it —
// there is no edit and no delete on this surface, and offering a second empty form would invite a
// graduate to fix a typo by adding a second stole to their class's order. The representative
// corrects any row from their own table.
//
// **Nothing here decides anything (Rules 2 and 3).** No price, no quantity, and no verdict: whether
// a name fits is measured server-side with harfbuzz against the master's own panel geometry, and
// the confirmation prints that answer through the same `RowVerdicts` the representative's table
// uses. The values go out as *values*; the canvas that reaches a print file is derived server-side
// at checkout.
//
// **Why the confirmation shows the stole's thumbnail and not a drawing of this name.** The
// representative's per-row preview (T13) substitutes the name into the master's own `canvas_json`,
// which it reads through the owner-scoped `/designs/{id}`. Handing that canvas to whoever holds a
// forwarded link is exactly the capability Q11 separated the two tokens to avoid — so a classmate
// gets the master thumbnail, their stored values, and the server's fitted-size verdict, which is
// what tells them whether to shorten the name while they still can.
export function NameEntryForm({ token }: { token: string }) {
  const t = useTranslations("ClassLink");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("ClassLink.errors");

  const link = useQuery(classLinkQuery(token));

  // What has been typed, keyed by the master's own field keys. Seeded lazily from the response
  // rather than by an effect: an absent key reads as `""`, which is the same thing the server
  // stores for a field left blank.
  const [values, setValues] = useState<Record<string, string>>({});
  const [submitted, setSubmitted] = useState<ClassEntry | null>(null);

  const submit = useMutation({
    mutationFn: (payload: Record<string, string>) => submitClassEntry(token, payload),
    onSuccess: (entry) => setSubmitted(entry),
  });

  if (link.isPending) {
    return <p className="text-sm text-neutral-500">{t("loading")}</p>;
  }
  if (link.isError) {
    return (
      <p role="alert" className="text-sm text-red-600">
        {errorMessage(link.error)}
      </p>
    );
  }

  const data = link.data;
  const stoleName = locale === "ar" ? data.stole_name_ar : data.stole_name_en;

  // The stole this class is ordering, for context. The thumbnail is the master's own — the design
  // as the representative drew it, placeholder and all — so it says *what garment* without saying
  // whose names are on the list.
  const stole = (
    <div className="space-y-2">
      {/* Plain <img>: a design thumbnail is an absolute storage URL, like a catalogue image —
          the reason `ProductCard` and `TemplatePicker` do the same. */}
      {data.thumbnail_url && (
        <img
          src={data.thumbnail_url}
          alt={t("stoleAlt", { stole: stoleName })}
          className="max-h-56 w-full rounded-md border border-neutral-200 object-contain"
        />
      )}
      <p className="text-sm text-neutral-600">{t("stole", { stole: stoleName })}</p>
    </div>
  );

  // Q13's one shot: what the server stored, and what it will look like pressed.
  if (submitted) {
    return (
      <section aria-labelledby="class-link-done" className="space-y-4">
        <h1 id="class-link-done" className="text-lg font-semibold">
          {t("doneTitle")}
        </h1>
        <p className="text-sm text-neutral-600">{t("doneIntro")}</p>

        <dl className="space-y-2 rounded-md border border-neutral-200 p-3">
          {data.fields.map((field) => (
            <div key={field} className="space-y-0.5">
              <dt className="text-xs text-neutral-500">{field}</dt>
              <dd dir="auto" className="text-base font-medium">
                {submitted.values[field] ?? ""}
              </dd>
            </div>
          ))}
        </dl>

        {/* The server's own verdict on this row — the person's one chance to notice that their
            name will be pressed smaller than the design draws it (Q9's first tier). */}
        <RowVerdicts issues={submitted.issues} />

        {stole}
        <p className="text-xs text-neutral-500">{t("doneNote")}</p>
      </section>
    );
  }

  if (!data.entries_open) {
    return (
      <section aria-labelledby="class-link-closed" className="space-y-3">
        <h1 id="class-link-closed" className="text-lg font-semibold">
          {t("closedTitle")}
        </h1>
        <p className="text-sm text-neutral-600">{t("closedIntro")}</p>
        {stole}
      </section>
    );
  }

  const busy = submit.isPending;

  return (
    <section aria-labelledby="class-link-heading" className="space-y-4">
      <div className="space-y-1">
        <h1 id="class-link-heading" className="text-lg font-semibold">
          {t("title")}
        </h1>
        <p className="text-sm text-neutral-600">{t("intro")}</p>
      </div>

      {stole}

      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy) submit.mutate(values);
        }}
      >
        {/* One input per marked field, in the master's canvas order. The label is the key itself:
            a field key is the customer's own word, lowercase ASCII by construction, and the shop
            has no bilingual label for one (Rule 4 — the same thing the table's headings show). */}
        {data.fields.map((field) => (
          <label key={field} className="block space-y-1">
            <span className="text-sm font-medium">{field}</span>
            <input
              type="text"
              dir="auto"
              value={values[field] ?? ""}
              disabled={busy}
              onChange={(event) =>
                setValues((current) => ({ ...current, [field]: event.target.value }))
              }
              className="block w-full rounded-md border border-neutral-300 px-3 py-2"
            />
          </label>
        ))}

        {submit.isError && (
          <p role="alert" className="text-sm text-red-600">
            {errorMessage(submit.error)}
          </p>
        )}

        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-md bg-neutral-900 px-4 py-3 text-white disabled:opacity-50"
        >
          {busy ? t("submitting") : t("submit")}
        </button>
        <p className="text-xs text-neutral-500">{t("oneShotNote")}</p>
      </form>
    </section>
  );
}
