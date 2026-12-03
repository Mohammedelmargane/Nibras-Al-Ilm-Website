import { queryOptions } from "@tanstack/react-query";

import { getAdminProduct, listAdminProducts } from "./admin";
import {
  listAdminClipArt,
  listAdminFonts,
  listAdminStoleColours,
  listAdminStoleStyles,
  listAdminStoles,
  listAdminTemplates,
  listAdminVinylColors,
} from "./admin-configurator";
import { listSettings } from "./admin-settings";
import { listShippingCities } from "./admin-shipping";
import { getDeliveryCities } from "./shipping";
import { getAdminInventory } from "./admin-inventory";
import { getReports } from "./reports";
import type { ReportParams } from "./reports";
import { getDpiReport } from "./assets";
import {
  listOutgoingMessages, getAdminOrder, listAdminOrders } from "./admin-orders";
import type { AdminOrderFilters } from "./admin-orders";
import { isJobPending, listProductionFiles } from "./production";
import { getProof } from "./proof";
import { getClassLink } from "./class-link";
import { getDesign } from "./designs";
import { getPersonalizationRows, getPersonalizationSet } from "./personalization";
import { ensureSession, getMe } from "./auth";
import { getCart } from "./cart";
import { getCategories, getCategoryProducts, getProduct } from "./catalogue";
import { getMeta } from "./meta";
import {
  getClipArt,
  getConfig,
  getFonts,
  getStoles,
  getTemplates,
  getVinylColors,
} from "./configurator";
import type { PrintMethod } from "./configurator";
import { quoteConfiguredDesign } from "./pricing";
import { useConfiguratorStore } from "../store/configurator";
import type { Locale } from "../../i18n/routing";

// Query-option factories shared between server prefetch (`getQueryClient().prefetchQuery` /
// `fetchQuery`) and client `useSuspenseQuery`, so keys and fetchers can never drift. Keys are
// locale-scoped — switching locale is a distinct cache entry with re-resolved content.
export function categoriesQuery(locale: Locale) {
  return queryOptions({
    queryKey: ["categories", locale] as const,
    queryFn: () => getCategories(locale),
  });
}

export function categoryProductsQuery(slug: string, locale: Locale) {
  return queryOptions({
    queryKey: ["category-products", slug, locale] as const,
    queryFn: () => getCategoryProducts(slug, locale),
  });
}

export function productQuery(slug: string, locale: Locale) {
  return queryOptions({
    queryKey: ["product", slug, locale] as const,
    queryFn: () => getProduct(slug, locale),
  });
}

// Site metadata (currency + the §9 upload rules). Unauthenticated, identical for every visitor and
// changed only when the shop edits a Setting row, so it is cached broadly and not keyed on locale —
// nothing in it is locale-resolved. The upload widget reads `upload.accepted_types` and
// `upload.max_bytes` from here rather than naming a format in TypeScript (Rule 4).
export function metaQuery() {
  return queryOptions({
    queryKey: ["meta"] as const,
    queryFn: getMeta,
  });
}

// --- Storefront cart (client-side; session-scoped) --------------------------
// The storefront session — bootstraps a guest session when none exists, so its csrf_token is the
// source every cart mutation reads. Kept on a distinct key from admin's ["me"] so browsing admin
// never spawns a guest session. Not retried (a create-then-get either works or is a real error).
export function sessionQuery() {
  return queryOptions({
    queryKey: ["session"] as const,
    queryFn: ensureSession,
    retry: false,
  });
}

// The cart is fetched client-side (session/cookie-scoped — not server-prefetchable). Locale-scoped
// because the backend resolves product names + currency per locale.
export function cartQuery(locale: Locale) {
  return queryOptions({
    queryKey: ["cart", locale] as const,
    queryFn: () => getCart(locale),
  });
}

// --- Configurator inventory (public read; locale-scoped) --------------------
// The T3 read API drives the §5.1 rule engine. Locale-scoped keys (names + currency are resolved
// per locale). Server data lives here in TanStack, never duplicated into the Zustand store (§5.2).
export function stolesQuery(locale: Locale) {
  return queryOptions({
    queryKey: ["configurator-stoles", locale] as const,
    queryFn: () => getStoles(locale),
  });
}

export function vinylColorsQuery(locale: Locale) {
  return queryOptions({
    queryKey: ["configurator-vinyl-colors", locale] as const,
    queryFn: () => getVinylColors(locale),
  });
}

// The `supports_arabic` filter (§5.7) is part of the key so the filtered and unfiltered lists are
// distinct cache entries. Not locale-scoped — a font family is not translated content.
export function fontsQuery(supportsArabic?: boolean) {
  return queryOptions({
    queryKey: ["configurator-fonts", supportsArabic ?? null] as const,
    queryFn: () => getFonts(supportsArabic),
  });
}

// The searchable clip-art library (§5.7). Keyed on the search term, category and page so each is a
// distinct cache entry; locale-scoped (names are resolved server-side). `keepPreviousData` isn't set
// — the picker shows its own pending state while a new search resolves.
export function clipArtQuery(params: {
  locale: Locale;
  q?: string;
  category?: string;
  limit?: number;
  offset?: number;
}) {
  const { locale, q, category, limit = 60, offset = 0 } = params;
  return queryOptions({
    queryKey: [
      "configurator-clip-art",
      locale,
      q ?? null,
      category ?? null,
      limit,
      offset,
    ] as const,
    queryFn: () => getClipArt({ locale, q, category, limit, offset }),
  });
}

// The pre-built template library (§5.7). Keyed on the category so each chip is a distinct cache
// entry; locale-scoped (names are resolved server-side). The response carries no canvas, so this
// stays a cheap query even on a phone — the design is fetched only when a template is chosen.
export function templatesQuery(params: { locale: Locale; category?: string }) {
  const { locale, category } = params;
  return queryOptions({
    queryKey: ["configurator-templates", locale, category ?? null] as const,
    queryFn: () => getTemplates({ locale, category }),
  });
}

// The §5.7 DPI verdict for one asset at one placed size (Phase-5 T10). Keyed on the placement, so
// dragging a scale handle produces a new entry and the badge tracks the drag; the sizes are rounded
// to a tenth of a millimetre so a sub-pixel jitter does not fire a request per animation frame.
// `retry: false` — a 404 (not this session's asset) is not transient.
export function dpiReportQuery(params: {
  assetId: string | null;
  widthMm: number;
  heightMm: number;
}) {
  const { assetId, widthMm, heightMm } = params;
  const width = Math.round(widthMm * 10) / 10;
  const height = Math.round(heightMm * 10) / 10;
  return queryOptions({
    queryKey: ["asset-dpi-report", assetId, width, height] as const,
    queryFn: () => getDpiReport(assetId as string, width, height),
    enabled: assetId !== null && width > 0 && height > 0,
    retry: false,
  });
}

// The §5.1 rule-engine config (the vinyl cap + method disabled-reason tooltips). Locale-scoped —
// the reasons are locale-resolved server-side.
export function configQuery(locale: Locale) {
  return queryOptions({
    queryKey: ["configurator-config", locale] as const,
    queryFn: () => getConfig(locale),
  });
}

// The live configured-stole quote (§4). Keyed on the config inputs **plus** `revision` — a counter
// the canvas→store sync bumps when the design changes — so the quote re-fetches on every canvas
// edit without hashing the payload in the key; the queryFn reads the current `canvasJson` at fetch
// time. Enabled only once a stole + method are chosen; `retry:false` because a 422 (invalid design)
// or 429 (rate limit) is not transient.
export function designQuoteQuery(params: {
  stoleBaseId: number | null;
  method: PrintMethod | null;
  quantity: number;
  revision: number;
  couponCode?: string;
}) {
  const { stoleBaseId, method, quantity, revision, couponCode } = params;
  return queryOptions({
    queryKey: [
      "design-quote",
      stoleBaseId,
      method,
      quantity,
      couponCode ?? null,
      revision,
    ] as const,
    queryFn: () =>
      quoteConfiguredDesign({
        stoleBaseId: stoleBaseId as number,
        method: method as PrintMethod,
        quantity,
        canvasJson: useConfiguratorStore.getState().canvasJson ?? {},
        couponCode,
      }),
    enabled: stoleBaseId !== null && method !== null,
    retry: false,
  });
}

// --- Admin (client-side; auth-gated, not locale-scoped) ---------------------
// The current session — its csrf_token is the single source for mutation headers. Not retried
// (a 401 means "no session", not a transient error); useAuth reads this.
export function meQuery() {
  return queryOptions({
    queryKey: ["me"] as const,
    queryFn: getMe,
    retry: false,
  });
}

// The admin product list is bilingual passthrough (both locales), so the key is locale-agnostic.
export function adminProductsQuery() {
  return queryOptions({
    queryKey: ["admin-products"] as const,
    queryFn: listAdminProducts,
  });
}

// The admin vinyl inventory (§11 restocking). Locale-agnostic for the same reason as the product
// list — the admin contract is a bilingual passthrough, so one cache entry serves both locales —
// and it includes retired rows, which the public `vinylColorsQuery` deliberately does not.
export function adminVinylColorsQuery() {
  return queryOptions({
    queryKey: ["admin-vinyl-colors"] as const,
    queryFn: listAdminVinylColors,
  });
}

// The three admin resources that describe a stole (§11). Locale-agnostic and inactive-inclusive
// for the same reason as the vinyl inventory: the admin contract is a bilingual passthrough, and
// retired rows are only visible here.
//
// Kept as three entries rather than one because they are three resources with three screens — but
// the stoles screen reads all three, since a pair is two ids and the labels live on its dimensions.
export function adminStoleColoursQuery() {
  return queryOptions({
    queryKey: ["admin-stole-colours"] as const,
    queryFn: listAdminStoleColours,
  });
}

export function adminStoleStylesQuery() {
  return queryOptions({
    queryKey: ["admin-stole-styles"] as const,
    queryFn: listAdminStoleStyles,
  });
}

export function adminStolesQuery() {
  return queryOptions({
    queryKey: ["admin-stoles"] as const,
    queryFn: listAdminStoles,
  });
}

// The admin font inventory (§11). Locale-agnostic like the rest of the admin contract, and
// inactive-inclusive: a retired family is only visible here, and it still has to be resolvable
// because designs that name it are still quoted and printed.
export function adminFontsQuery() {
  return queryOptions({
    queryKey: ["admin-fonts"] as const,
    queryFn: listAdminFonts,
  });
}

// The shop's own configuration (§11 extension). No parameters: the screen shows every row and
// decides locally which are editable, because `editable` travels on each one.
export function adminSettingsQuery() {
  return queryOptions({
    queryKey: ["admin-settings"] as const,
    queryFn: listSettings,
  });
}

// The delivery-city table as the shop edits it (T42). Every mutation on that screen invalidates this
// key, so a saved fee is what the table shows next.
export function adminShippingCitiesQuery() {
  return queryOptions({
    queryKey: ["admin-shipping-cities"] as const,
    queryFn: listShippingCities,
  });
}

// The checkout's city list, each city named in the customer's language with its fee (T42).
export function deliveryCitiesQuery(locale: Locale) {
  return queryOptions({
    queryKey: ["delivery-cities", locale] as const,
    queryFn: () => getDeliveryCities(locale),
  });
}

// The admin clip-art library and the admin template library (§11, §5.7) — the last two
// configurator-inventory resources. Locale-agnostic and inactive-inclusive like the rest of the
// admin contract: the customer's `clipArtQuery` / `templatesQuery` are locale-keyed because the
// server resolves one name per row for them, and they never show a retired row at all.
//
// Unpaginated, unlike the customer's clip-art search: the library is the shop's own inventory, and
// an admin looking for a mark to retire wants the whole list in front of them rather than a search
// box that hides what they are trying to find.
export function adminClipArtQuery() {
  return queryOptions({
    queryKey: ["admin-clip-art"] as const,
    queryFn: listAdminClipArt,
  });
}

export function adminTemplatesQuery() {
  return queryOptions({
    queryKey: ["admin-templates"] as const,
    queryFn: listAdminTemplates,
  });
}

// The §11 stock view — every active stole pair and vinyl roll with what is left of it, already
// banded against the shop's thresholds. Locale-agnostic like the rest of the admin contract.
//
// One entry serves both readers: the inventory screen and the dashboard's low-stock banner. That is
// the point rather than an economy — the banner's "is anything low" and the screen's "here is what
// is low" are the same question, and answering it twice is how the two of them start disagreeing.
export function adminInventoryQuery() {
  return queryOptions({
    queryKey: ["admin-inventory"] as const,
    queryFn: getAdminInventory,
  });
}

// The §11 reporting dashboard (phase-7 T17/T18) — all five report lines over one window, in one
// response. Keyed on the window itself, so each period the shop looks at is its own cache entry and
// going back to last month does not re-aggregate it. Locale-agnostic like the rest of the admin
// contract: the payload carries both name columns and the screen picks one.
//
// **`retry: false`.** The only failures this route has are the two 400s about the *window the
// caller asked for* — `from` after `to`, or a range wider than `reports.max_range_days`. Neither
// becomes valid on the third attempt, and retrying them silently delays the specific wording
// (§13.1) that tells the staff member which of the two dates to change.

export function adminReportsQuery({ from, to, granularity }: ReportParams) {
  return queryOptions({
    queryKey: ["admin-reports", from ?? null, to ?? null, granularity] as const,
    queryFn: () => getReports({ from, to, granularity }),
    retry: false,
  });
}

export function adminProductQuery(id: number) {
  return queryOptions({
    queryKey: ["admin-product", id] as const,
    queryFn: () => getAdminProduct(id),
  });
}

// The admin order queue (§11). Keyed on the status/method filters so each filter combination is a
// distinct cache entry. Not locale-scoped — the queue rows carry no locale-resolved content.
export function adminOrdersQuery(filters: AdminOrderFilters) {
  return queryOptions({
    queryKey: [
      "admin-orders",
      filters.status ?? null,
      filters.paymentMethod ?? null,
      filters.printMethod ?? null,
      filters.productionDay ?? null,
    ] as const,
    queryFn: () => listAdminOrders(filters),
  });
}

// One order's staff detail. Locale-scoped because the backend resolves product/shipping names +
// currency per locale.
export function adminOrderQuery(orderNumber: string, locale: Locale) {
  return queryOptions({
    queryKey: ["admin-order", orderNumber, locale] as const,
    queryFn: () => getAdminOrder(orderNumber, locale),
  });
}

// The messages the shop can send this customer now (§10 click-to-send). Re-read after any
// mutation, because which message is worth sending depends on the order's current state.
export function adminOrderMessagesQuery(orderNumber: string) {
  return queryOptions({
    queryKey: ["admin-order-messages", orderNumber] as const,
    queryFn: () => listOutgoingMessages(orderNumber),
  });
}

// An order's rendered production artefacts (§6/§11). Keyed on the job id as well as the order so a
// freshly enqueued generation is a distinct cache entry rather than a stale list. Polls itself
// while the RQ job is still working — the worker renders off the request path, so there is nothing
// to await; `refetchInterval` returns false once the job settles (or was never started), which is
// what stops the polling. Not locale-scoped: an artefact list carries no translated content.
export function adminProductionFilesQuery(orderNumber: string, jobId: string | null) {
  return queryOptions({
    queryKey: ["admin-production-files", orderNumber, jobId] as const,
    queryFn: () => listProductionFiles(orderNumber, jobId),
    refetchInterval: (query) => (isJobPending(query.state.data?.job_status) ? 1500 : false),
  });
}

// --- Customer proof approval (§8; no session, no CSRF) ----------------------
// The tokenised, no-login proof (T11). Deliberately outside every session-scoped key above: this
// query must never depend on `sessionQuery`, because the customer approving a proof has no account
// and the token is the only credential. `retry: false` — a 404 is a dead token, not a blip.
export function proofQuery(token: string) {
  return queryOptions({
    queryKey: ["proof", token] as const,
    queryFn: () => getProof(token),
    retry: false,
  });
}

// --- The §7 class roster (session-scoped; no prefetch) ----------------------
// A set belongs to the guest session or the user that created it, exactly like a design, so
// neither of these is server-prefetchable. **Not locale-scoped:** a row is the values the
// representative typed and a verdict is a machine code the client localizes — there is no
// locale-resolved content in either payload, so switching language must not refetch the table.
//
// `retry: false` on both. A 404 here is a set this session does not own (indistinguishable from a
// missing one, by design), which retrying cannot fix; and the rows route is rate-limited because a
// read of it re-shapes every name in the table through harfbuzz, so a retry storm is the one thing
// that makes a slow table slower.
export function personalizationSetQuery(setId: string) {
  return queryOptions({
    queryKey: ["personalization-set", setId] as const,
    queryFn: () => getPersonalizationSet(setId),
    retry: false,
  });
}

// The master a class roster hangs off (§7 item 1). Session-scoped like the set itself, so it is
// not prefetchable and a 404 is a design this session does not own — the same generic answer a
// missing one gets, which no retry improves on.
//
// **Not locale-scoped:** a canvas is geometry and customer-authored text, with no locale-resolved
// content anywhere in it. Read by the per-row preview (T13), which needs the master's own canvas to
// substitute a graduate's name into for drawing — never to send anywhere (Rule 1).
export function designQuery(designId: string) {
  return queryOptions({
    queryKey: ["design", designId] as const,
    queryFn: () => getDesign(designId),
    retry: false,
  });
}

// The stored table **and its verdicts**, re-measured server-side on every read (§7 item 3). The
// verdicts are the product here: nothing on the client decides whether a name fits (Rule 3), so
// this query is the only source of a row's status. It keeps the shared 60 s `staleTime`
// (`lib/api/query-client.ts`) rather than asking for a shorter one — a verdict does go out of date
// when the shop edits the master's font or `configurator.min_text_height_mm`, but a write answers
// with fresh verdicts of its own, and re-measuring a 200-row table on every remount would spend the
// rate-limit budget to learn what the last response already said.
export function personalizationRowsQuery(setId: string) {
  return queryOptions({
    queryKey: ["personalization-rows", setId] as const,
    queryFn: () => getPersonalizationRows(setId),
    retry: false,
  });
}

// The **public** class link (T9/T14) — outside every session-scoped key above, exactly as
// `proofQuery` is: the graduate opening it has no account and the set's own share token is the only
// credential (phase-6 Q11). Not locale-scoped either — the payload carries both stole names and the
// page picks one, so switching language must not refetch.
//
// `retry: false`: a 404 is an unknown or revoked token, which retrying cannot fix, and the route is
// IP rate-limited in a budget a whole graduating class shares.
export function classLinkQuery(token: string) {
  return queryOptions({
    queryKey: ["class-link", token] as const,
    queryFn: () => getClassLink(token),
    retry: false,
  });
}
