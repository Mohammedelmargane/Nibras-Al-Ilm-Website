import { API_BASE_URL } from "../../playwright.config";

// Fail the run in one readable line when the API is not up, instead of letting every spec discover
// it separately as twenty selector timeouts. `make test-e2e` starts the API itself, so reaching
// this message means either the target was bypassed or uvicorn died on boot.
export default async function globalSetup(): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/health`);
  } catch (error) {
    throw new Error(
      `e2e: no API at ${API_BASE_URL} (${String(error)}). Run these specs with \`make test-e2e\`, ` +
        `which resets nibras_scratch and starts the API against it.`,
    );
  }
  // `degraded` is a pass: §14's /health reports Redis and storage as non-critical, and neither of
  // these two paths writes a production artefact. A `unhealthy` 503 means the database is down,
  // which no amount of retrying in a spec will fix.
  if (!response.ok) {
    const body = await response.text();
    throw new Error(`e2e: API at ${API_BASE_URL} is unhealthy (${response.status}): ${body}`);
  }
}
