import { API_BASE_URL, ApiError, extractCode } from "./client";

// Fetching **bytes** from the API, as opposed to JSON (SPEC §13.5).
//
// Two staff surfaces need this and neither can use a plain `<a href>`: §6 production artefacts live
// under the `production/` prefix and §9 customer artwork under `artwork/`, and `app.main` serves
// neither (`core.storage.PUBLIC_STORAGE_PREFIXES`). Both come back through a route behind
// `require_role(admin | production_staff)`, so the request has to carry the session — and a bare
// link would render the backend's localizable `{"code": …}` refusal as a raw JSON page instead of a
// message. Extracted from `lib/api/production` at phase-7 T7, when the artwork panel became the
// second caller.
//
// `apiFetch` is not the seam these share: it exists to parse and validate JSON, which is exactly
// what a PDF is not. Failures still land on the same `ApiError` path as every other call, so one
// `useApiErrorMessage` bag words them all.

export async function fetchBinary(path: string): Promise<Response> {
  const response = await fetch(`${API_BASE_URL}${path}`, { credentials: "include" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      extractCode(body),
      null,
      response.headers.get("X-Request-ID"),
    );
  }
  return response;
}

// Pull the filename out of `Content-Disposition`, falling back to what the caller suggests. Not
// user-facing copy (it is a file name the backend chose — and the backend chooses it deliberately,
// naming each file after the order and the graduate it belongs to), so it is not a message-file
// string.
export function filenameFrom(disposition: string | null, fallback: string): string {
  const match = disposition?.match(/filename="?([^";]+)"?/);
  return match ? match[1] : fallback;
}

// Hand a fetched blob to the browser as a download. The object URL is same-origin, so the
// `download` attribute is honoured even though the API is not.
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}

// Fetch a path and save it under the name the server gave it.
export async function downloadBinary(path: string, fallbackName: string): Promise<void> {
  const response = await fetchBinary(path);
  saveBlob(
    await response.blob(),
    filenameFrom(response.headers.get("Content-Disposition"), fallbackName),
  );
}

// An object URL for a path, for an inline preview. The caller **must** `URL.revokeObjectURL` it
// when the preview goes away, or every poll of the surrounding list leaks a file.
export async function objectUrlFor(path: string): Promise<string> {
  return URL.createObjectURL(await (await fetchBinary(path)).blob());
}
