import { formatList, formatNumber, type NumeralSystem } from "../format/numerals";
import type { AcceptedArtworkType } from "../api/meta";
import type { PreflightFinding } from "../api/uploads";
import type { Locale } from "../../i18n/routing";

// The pure half of the §9 upload widget (SPEC §9, §12; phase-7 T6). Everything the widget decides
// that is not React lives here so it can be tested without a DOM: which message key a finding
// resolves to, which findings the customer must acknowledge, what numbers get interpolated into the
// sentence, and what the file picker will accept.
//
// **Nothing here is a verdict.** `services/cart._validate_upload_line` recomputes every finding
// server-side at cart-add and again at checkout, against the size actually ordered and the
// thresholds in force then (Rule 3). What this module produces is the *display* of the report the
// server already computed, and the gate on a button — a customer who defeats it reaches the same
// `cart.artwork_warnings_unacknowledged` the server has been raising since T5.
//
// **Rule 4 runs through the whole file.** No format, extension, size or threshold is named in this
// TypeScript: the accepted types and the cap come from `GET /meta` (`upload.accepted_types` /
// `upload.max_bytes` Setting rows) and the ordered millimetres come from the variant's own
// `attributes` (D12) — the same numbers `services/preflight.ordered_size` reads.

// The severity vocabulary `services/preflight` emits. §9's posture is a type, not a comment: there
// is **no blocking member** — the only refusal is a file that will not open, which never becomes a
// row and arrives as `preflight.corrupt` on the upload request instead.
export const SEVERITY_OK = "ok";
export const SEVERITY_WARN = "warn";
export const SEVERITY_NOT_CHECKED = "not_checked";

// `preflight.dpi` → `dpi`. The bag is keyed on the suffix (`Preflight.dpi.warn`), matching
// `backend/tests/test_message_parity.py`, which asserts every check × every severity in both
// locales.
export function checkKey(code: string): string {
  return code.replace(/^preflight\./, "");
}

// The message key one finding resolves to, inside the `Preflight` namespace.
//
// One check has two ways of being `ok` and the bag carries wording for both: a pure-vector file has
// no bitmap to run out of pixels, so "sharp at 300 DPI" would be a measurement it does not have.
// `_check_dpi` marks that case `vector: true` and this is where it is read.
export function findingMessageKey(finding: PreflightFinding): string {
  const key = checkKey(finding.code);
  if (key === "dpi" && finding.severity === SEVERITY_OK && finding.detail.vector === true) {
    return `${key}.ok_vector`;
  }
  return `${key}.${finding.severity}`;
}

// The codes the customer is being asked to accept, in the order the server reported them. §9's
// results are warnings, not blocks, so this is the whole of what stands between the file and the
// cart — and an `ok` or `not_checked` finding is never tickable, because there is nothing to
// consent to.
export function warningCodes(findings: readonly PreflightFinding[]): string[] {
  return findings.filter((f) => f.severity === SEVERITY_WARN).map((f) => f.code);
}

// What is still unticked. The add-to-cart button is enabled on this being empty; the server decides
// the same thing again from its own recomputed set (Rule 3).
export function unacknowledgedCodes(
  findings: readonly PreflightFinding[],
  acknowledged: Iterable<string>,
): string[] {
  const ticked = new Set(acknowledged);
  return warningCodes(findings).filter((code) => !ticked.has(code));
}

// The values a finding's sentence interpolates, **pre-formatted as strings**.
//
// Formatted here rather than handed to next-intl as numbers for two reasons: the §12 numeral system
// is a display preference resolved by `lib/format/numerals`, not by ICU's locale default, and the
// backend reports these to one decimal place (`preflight._round`) — passing `91.9` through Intl's
// default would print three. Lists are joined for the same reason: `{missing}` is one placeholder
// and the fonts finding carries an array of names behind it.
export function findingValues(
  finding: PreflightFinding,
  { locale, numeralSystem }: { locale: Locale; numeralSystem: NumeralSystem },
): Record<string, string> {
  const values: Record<string, string> = {};
  for (const [key, raw] of Object.entries(finding.detail)) {
    if (typeof raw === "number") {
      values[key] = formatNumber(raw, { locale, numeralSystem, maximumFractionDigits: 1 });
    } else if (Array.isArray(raw)) {
      values[key] = formatList(raw.map(String), { locale });
    } else if (typeof raw === "string") {
      values[key] = raw;
    }
  }
  return values;
}

// The `<input accept>` attribute, built from the shop's own rows (Rule 4). Extensions **and**
// content types, because a browser matches either and some systems report no MIME for `.ai` or
// `.eps` at all. This is a picker hint and nothing more — the server decides the type from the
// file's magic bytes and never from its name (§13.6), so a file that slips past it is refused with
// `artwork.unsupported_type` rather than accepted.
export function acceptAttribute(types: readonly AcceptedArtworkType[]): string {
  const tokens = new Set<string>();
  for (const type of types) {
    for (const extension of type.extensions) {
      tokens.add(`.${extension}`);
    }
    if (type.content_type) {
      tokens.add(type.content_type);
    }
  }
  return [...tokens].join(",");
}

// The extensions a customer may bring, for the "we accept …" line under the picker. Display copy
// built from the same rows, so it cannot drift from what the sniffer will take.
export function acceptedExtensions(types: readonly AcceptedArtworkType[]): string[] {
  return [...new Set(types.flatMap((type) => type.extensions))];
}

export type OrderedSize = { widthMm: number; heightMm: number };

// The printed size a variant names, in millimetres (D12) — the same pair
// `services/preflight.ordered_size` reads off the same JSONB, which is the point of storing them
// there rather than mapping a SKU to ISO 216 in code.
//
// `null` for any variant that carries no dimensions, which is every stole and colour variant in the
// catalogue. Answering `null` rather than `NaN` is the whole job: a size the widget cannot state is
// one the DPI check reports `not_checked` with a reason, not one it measures against zero.
export function variantOrderedSize(attributes: Record<string, unknown>): OrderedSize | null {
  const width = attributes.width_mm;
  const height = attributes.height_mm;
  if (typeof width !== "number" || typeof height !== "number") return null;
  if (!(width > 0) || !(height > 0)) return null;
  return { widthMm: width, heightMm: height };
}

// The variant's own name for its size, in the reader's language, with the §12 fallback: the other
// locale, then nothing — the caller shows the SKU instead. Bilingual at the database level is §12's
// rule and `attributes` is where this product type keeps it.
// Tried in order after the reader's own locale. Enumerated rather than "the first string in the
// dict": `attributes` is free-form JSONB and a sibling key that happened to be a string — a colour
// name, a finish — would be shown to the customer as the size they are ordering.
const LOCALE_FALLBACK_ORDER: readonly Locale[] = ["ar", "en"];

export function variantSizeLabel(
  attributes: Record<string, unknown>,
  locale: Locale,
): string | null {
  for (const candidate of [locale, ...LOCALE_FALLBACK_ORDER]) {
    const value = attributes[`size_${candidate}`];
    if (typeof value === "string" && value.trim()) return value;
  }
  return null;
}
