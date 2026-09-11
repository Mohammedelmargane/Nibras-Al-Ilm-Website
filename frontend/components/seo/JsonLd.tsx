import { serialiseJsonLd, type ProductJsonLd } from "../../lib/seo/product-jsonld";

// Embeds a JSON-LD document in the page head-stream (§14). A server component with no state and
// no client bundle cost — the markup is the whole feature.
//
// `dangerouslySetInnerHTML` is required here and is not dangerous *because* the payload goes
// through `serialiseJsonLd`, which escapes `<`. React's usual JSX escaping cannot be used: it
// would HTML-escape the quotes inside the JSON and produce a document no parser accepts.
export function JsonLd({ document }: { document: ProductJsonLd }) {
  return (
    <script
      type="application/ld+json"
      dangerouslySetInnerHTML={{ __html: serialiseJsonLd(document) }}
    />
  );
}
