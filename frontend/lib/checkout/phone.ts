// Phone numbers at checkout: digits only (product owner, 2026-09-16).
//
// **Converted, not just filtered.** The shop is Arabic-first, and an Arabic keyboard types
// Arabic-Indic digits (٠١٢…) — or, on many phones, the Extended Arabic-Indic set (۰۱۲…). A filter
// that kept only `0-9` would silently erase every digit such a customer typed. Both sets become
// their Western equivalents, which is what the server stores and what WhatsApp and a courier dial.
// Anything else — spaces, dashes, a `+`, letters — is dropped as it is typed.
//
// The length bounds mirror the server's `PhoneDigits` (backend/app/schemas/checkout.py), which is the
// real check: a local landline through a full international number with its `00` prefix.

export const PHONE_MIN_DIGITS = 6;
export const PHONE_MAX_DIGITS = 15;

const ARABIC_INDIC_ZERO = 0x0660;
const EXTENDED_ARABIC_INDIC_ZERO = 0x06f0;

/** Keep only digits, converting Arabic-Indic ones, and cap at the longest number accepted. */
export function phoneDigits(input: string): string {
  let digits = "";
  for (const char of input) {
    const code = char.codePointAt(0) ?? 0;
    if (char >= "0" && char <= "9") {
      digits += char;
    } else if (code >= ARABIC_INDIC_ZERO && code <= ARABIC_INDIC_ZERO + 9) {
      digits += String(code - ARABIC_INDIC_ZERO);
    } else if (code >= EXTENDED_ARABIC_INDIC_ZERO && code <= EXTENDED_ARABIC_INDIC_ZERO + 9) {
      digits += String(code - EXTENDED_ARABIC_INDIC_ZERO);
    }
  }
  return digits.slice(0, PHONE_MAX_DIGITS);
}

/** Whether a (already digits-only) value is a phone number the server will accept. */
export function isValidPhone(value: string): boolean {
  return (
    /^[0-9]+$/.test(value) && value.length >= PHONE_MIN_DIGITS && value.length <= PHONE_MAX_DIGITS
  );
}
