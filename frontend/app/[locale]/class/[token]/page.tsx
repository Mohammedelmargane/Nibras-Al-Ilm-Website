import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { NameEntryForm } from "../../../../components/personalization/NameEntryForm";
import { isValidLocale } from "../../../../i18n/routing";

type PageParams = { locale: string; token: string };

// §7's shareable class link — `{public_web_base_url}/{locale}/class/{token}`, the address the
// representative forwards to their class. The token is the **set's** own share token (phase-6 Q11),
// never the master design's: this page opens a name form, and a design token opens the editor.
//
// **Outside the `(shop)` route group on purpose.** Every storefront route lives under
// `app/[locale]/(shop)/`, which is where `SiteHeader` is rendered; this one sits directly under the
// locale layout and therefore carries no shop navigation. A graduate arriving from a forwarded
// message is here to type their own name, not to browse — and the header's cart and account links
// are the shop asking a question this person has no reason to answer.
//
// **No login, and no server prefetch.** The token is a credential, so it is redeemed from the
// browser rather than fetched during SSR — this page must never bake a class list's field list into
// HTML a cache or a log could keep. Same rule as `(shop)/proof/[token]/page.tsx`.
export default async function ClassLinkPage({ params }: { params: Promise<PageParams> }) {
  const { locale, token } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);

  return (
    <main className="mx-auto max-w-md space-y-4 p-4">
      <NameEntryForm token={decodeURIComponent(token)} />
    </main>
  );
}
