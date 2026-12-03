"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { adminOrderMessagesQuery } from "../../../lib/api/queries";

// §10 click-to-send WhatsApp (T35).
//
// §10 makes WhatsApp the shop's primary channel and the platform's own delivery is a stub, so every
// notification the system composes currently reaches nobody. This is the version that needs no
// provider: the shop opens a link with the message already written, in its own WhatsApp account,
// and presses send.
//
// **It is deliberately honest about what it is.** A click-to-send link cannot report delivery — we
// hand a composed message to a person and never learn whether they sent it — so nothing here says
// "sent", shows a tick, or keeps a log that would imply one. The body is shown in full rather than
// summarised, because the one thing the shop needs before pressing send is to read what it is
// about to send.
//
// Which messages appear depends on the order's state, so this re-reads after every mutation the
// detail page makes.
export function MessagePanel({ orderNumber }: { orderNumber: string }) {
  const t = useTranslations("AdminOrders.messages");
  const { data, isPending, isError } = useQuery(adminOrderMessagesQuery(orderNumber));

  if (isPending || isError || data.messages.length === 0) {
    return null;
  }

  return (
    <section className="space-y-3 rounded border p-4">
      <div className="space-y-1">
        <h2 className="text-lg font-semibold">{t("title")}</h2>
        <p className="max-w-prose text-sm text-gray-600">{t("intro")}</p>
      </div>

      <ul className="space-y-3">
        {data.messages.map((message) => (
          <li key={message.template} className="space-y-2 rounded border border-dashed p-3">
            <p className="text-sm font-medium">
              {t.has(`template.${message.template}`)
                ? t(`template.${message.template}`)
                : message.template}
            </p>
            {/* The real text, in the customer's language. `white-space: pre-wrap` keeps the
                template's own line breaks, which is how the message will actually arrive. */}
            <p className="whitespace-pre-wrap text-sm text-gray-700">{message.body}</p>
            {message.wa_url === null ? (
              <p className="text-sm text-amber-700">{t("noNumber")}</p>
            ) : (
              <a
                href={message.wa_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-block rounded bg-black px-4 py-2 text-sm text-white"
              >
                {t("open")}
              </a>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
