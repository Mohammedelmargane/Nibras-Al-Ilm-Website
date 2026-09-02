import ar from "../../messages/ar.json";
import en from "../../messages/en.json";

// Specs address the UI by **message key**, never by copy (§12 / CLAUDE.md: user-facing strings live
// in message files). Two reasons beyond tidiness: a spec that hardcodes "أضف إلى السلة" silently
// stops testing anything the day the shop rewords the button, and a bilingual product needs its
// browser tests to be able to run either locale without a second set of literals.
//
// This resolves against the same JSON next-intl loads, so a key a spec names has to exist in the
// locale it names it in — a typo is a test failure at the first call, not a selector that never
// matches.

const CATALOGUE = { ar, en } as const;

export type Locale = keyof typeof CATALOGUE;

// The message files nest; `resolveJsonModule` types them as deep object literals whose exact shape
// differs between the two locales, so the walk is done over `unknown` and validated at the leaf.
function lookup(locale: Locale, key: string): string {
  let node: unknown = CATALOGUE[locale];
  for (const segment of key.split(".")) {
    if (typeof node !== "object" || node === null || !(segment in node)) {
      throw new Error(`e2e: no message "${key}" in messages/${locale}.json`);
    }
    node = (node as Record<string, unknown>)[segment];
  }
  if (typeof node !== "string") {
    throw new Error(`e2e: message "${key}" in messages/${locale}.json is not a string`);
  }
  return node;
}

/**
 * The message at `key` for `locale`, with any `{name}` placeholders substituted from `values`.
 *
 * Deliberately not an ICU implementation: a spec that needs a plural or a number format is a spec
 * asserting on formatting rather than on behaviour, and should assert on the stable half of the
 * string instead. `t` throws on a missing key so a rename in the message files surfaces here.
 */
export function t(locale: Locale, key: string, values: Record<string, string> = {}): string {
  return Object.entries(values).reduce(
    (message, [name, value]) => message.replaceAll(`{${name}}`, value),
    lookup(locale, key),
  );
}

/**
 * The leading, placeholder-free part of a message — what to match on when the rest of the sentence
 * is an ICU construct this helper does not render. Empty values are rejected rather than silently
 * producing a selector that matches every element on the page.
 */
export function tPrefix(locale: Locale, key: string): string {
  const prefix = lookup(locale, key).split("{")[0].trim();
  if (prefix === "") throw new Error(`e2e: message "${key}" begins with a placeholder`);
  return prefix;
}
