// The browser twin of `backend/app/core/observability.scrub_url` (SPEC §13.5/§13.7, phase-7 T19).
//
// Two links in this app put a **capability secret in the URL**, and an error tracker attaches the
// URL to every event it sends:
//
//   * §8's proof link, `/{locale}/proof/{token}` — approves or rejects a customer's proof;
//   * §7's class link, `/{locale}/class/{token}` — opens a graduating class's roster.
//
// Neither needs a session. A stack trace carrying one is a stack trace carrying the credential, so
// the token segment is replaced before an event leaves the page. §13.5's signed storage URLs carry
// the same problem in `?sig=`/`?exp=`, and are handled the same way.
//
// **The path itself survives.** Which page failed is the whole diagnostic value of the URL; the
// token is the only part that is a secret. Kept as a pure module under `lib/` so vitest can drive
// it off-DOM (CONVENTIONS §4), and deliberately written to the same rule as the Python twin so the
// two tiers redact the same things.

export const REDACTED = "***redacted***";

// A path segment whose *next* segment is a capability token. Matching on the parent means the
// locale-prefixed frontend routes (`/ar/proof/<token>`) need no separate rule.
const TOKEN_PATH_PARENTS = new Set(["proof", "class"]);

// Query parameters that are capability material rather than data.
const SENSITIVE_QUERY_PARAMS = new Set(["sig", "exp", "token", "share_token"]);

// `URL` needs an absolute input. A relative path is resolved against this throwaway origin and the
// origin is stripped back off, so one code path handles both shapes.
const RELATIVE_BASE = "https://scrub.invalid";

export function scrubUrl(url: string): string {
  if (!url || !url.includes("/")) return url;

  const isRelative = !/^[a-z][a-z0-9+.-]*:/i.test(url);
  let parsed: URL;
  try {
    parsed = new URL(url, isRelative ? RELATIVE_BASE : undefined);
  } catch {
    // A value we cannot parse is one we cannot reason about, and an error tracker is not the place
    // to send those on a guess.
    return REDACTED;
  }

  const segments = parsed.pathname.split("/");
  for (let i = 0; i < segments.length - 1; i += 1) {
    if (TOKEN_PATH_PARENTS.has(segments[i].toLowerCase()) && segments[i + 1]) {
      segments[i + 1] = REDACTED;
    }
  }
  parsed.pathname = segments.join("/");

  for (const key of [...parsed.searchParams.keys()]) {
    if (SENSITIVE_QUERY_PARAMS.has(key.toLowerCase())) {
      parsed.searchParams.set(key, REDACTED);
    }
  }

  // `URL` percent-encodes on the way out, which would render the marker as `%2A%2A%2A…` and read
  // like a mangled value rather than a removed one.
  const out = parsed.toString().replaceAll(encodeURIComponent(REDACTED), REDACTED);
  return isRelative ? out.slice(RELATIVE_BASE.length) : out;
}
