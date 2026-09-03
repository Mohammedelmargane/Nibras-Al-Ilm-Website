import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { ProofApproval } from "../../../../../components/proof/ProofApproval";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string; token: string };

// The §8 tokenised proof-approval page — the address `services/proof.proof_url` puts in the
// customer's notification: `{public_web_base_url}/{locale}/proof/{token}`.
//
// **No login, and no server prefetch.** The token is a credential, so it is redeemed from the
// browser like the guest order lookup rather than fetched during SSR — this page must never bake a
// proof into HTML a cache or a log could keep. The shell validates the locale and hands the token
// to the client component; everything else is §8's business.
export default async function ProofPage({ params }: { params: Promise<PageParams> }) {
  const { locale, token } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);

  return (
    <main className="p-6">
      <ProofApproval token={decodeURIComponent(token)} />
    </main>
  );
}
