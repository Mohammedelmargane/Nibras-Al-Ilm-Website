"""Application settings.

This module is the *only* place that reads process environment / ``.env`` (CONVENTIONS
§3). Everything else imports the ``settings`` singleton. Values come from ``.env`` (see
``.env.example`` for every documented key); dev-friendly defaults let tests and a bare
checkout instantiate ``Settings()`` without a populated ``.env``.
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# The backend `.env` lives at `backend/.env` (see SETUP.md / backend/.env.example). Anchor
# to an absolute path so it loads regardless of the working directory — `make dev-api` runs
# uvicorn from `backend/`, tests run from `backend/`, and a developer may launch from the
# repo root. (config.py is backend/app/core/config.py → parents[2] is `backend/`.)
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application ---------------------------------------------------------
    app_env: str = "development"
    log_level: str = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    # --- Security / sessions -------------------------------------------------
    secret_key: str = "change-me-generate-a-random-48-byte-value"
    session_cookie_name: str = "nibras_session"
    session_ttl_seconds: int = 1_209_600
    session_cookie_secure: bool = False
    session_cookie_samesite: str = "lax"
    csrf_header_name: str = "X-CSRF-Token"

    # --- Database (PostgreSQL 16) -------------------------------------------
    database_url: str = "postgresql+asyncpg://nibras:nibras@localhost:5432/nibras_dev"
    # Separate database for the test suite (rollback-per-test). Unset in production; the
    # DB-touching tests fail loudly rather than silently skip when this is missing.
    test_database_url: str | None = None

    # --- Redis --------------------------------------------------------------
    redis_url: str = "redis://localhost:6379/0"

    # --- Background worker / RQ job queue (SPEC §1/§14/§16) ------------------
    # The RQ queue jobs (notification dispatch now, production renders in T10) land on. The
    # broker is `redis_url` above (a separate *sync* connection — RQ is synchronous).
    queue_name: str = "nibras"
    # When false, `enqueue` runs the job inline in-process instead of handing it to a worker —
    # a dev/test escape hatch so a running worker is not required. Leave true in production.
    queue_is_async: bool = True
    # Per-job timeout (seconds); 10 min of headroom for the heavier production renders (T10).
    queue_default_timeout: int = 600

    # --- Pricing (SPEC §4, §13.4) -------------------------------------------
    # Read-through cache TTL for per-variant pricing lookups on the quote endpoint.
    pricing_cache_ttl_seconds: int = 60
    # Fixed-window rate limit for the public POST /pricing/quote (per client IP).
    quote_rate_limit_max: int = 60
    quote_rate_limit_window_seconds: int = 60
    # Fixed-window rate limit for POST /orders/lookup (per client IP) — blunts phone brute-forcing
    # a known order number (§13.8).
    order_lookup_rate_limit_max: int = 10
    order_lookup_rate_limit_window_seconds: int = 60
    # Fixed-window rate limit for design saves — POST/PUT /designs (per client IP, §13.4).
    design_save_rate_limit_max: int = 30
    design_save_rate_limit_window_seconds: int = 60
    # Fixed-window rate limit for customer image uploads — POST /assets (per client IP, §13.4).
    # Tighter than design saves: an upload costs storage, not just a row.
    asset_upload_rate_limit_max: int = 20
    asset_upload_rate_limit_window_seconds: int = 60

    # Fixed-window rate limit for the §7 class-roster routes — POST /personalization-sets, its
    # row write and its two measuring reads (per client IP, §13.4). Tighter than design saves:
    # every one of them shapes a whole table through harfbuzz, so a `GET` here costs what a
    # quote costs, not what a row read costs.
    personalization_rate_limit_max: int = 20
    personalization_rate_limit_window_seconds: int = 60

    # Fixed-window rate limit for the §7 **class link** — the public, unauthenticated name-entry
    # form §13.4 names explicitly (per client IP). Its own bucket, not the roster's: the two have
    # different audiences, and a classmate exhausting the representative's budget (or the reverse)
    # would be a denial of service bought with a shared counter.
    #
    # 30/min because a graduating class typically shares one campus or café NAT: a classmate costs
    # two hits (load the form, submit it), so this is ~15 people a minute from a single address —
    # comfortably above a real class trickling in, and far below what would make the POST's
    # harfbuzz pass worth abusing.
    class_link_rate_limit_max: int = 30
    class_link_rate_limit_window_seconds: int = 60

    # The §8 proof endpoints are unauthenticated capability-by-token, so they are the one surface a
    # token could be guessed at; rate-limited per IP like the guest order lookup (§13.8).
    proof_rate_limit_max: int = 20
    proof_rate_limit_window_seconds: int = 60

    # --- Storage (StorageBackend abstraction, SPEC §1/§13.3) ----------------
    storage_backend: str = "local"
    storage_local_root: str = "./storage"
    storage_local_base_url: str = "http://localhost:8000/media"
    # How long a signed storage URL stays valid (§13.5). Lives here rather than in a `Setting` row
    # because `StorageBackend.url_for` is synchronous and holds no DB session: a row would make the
    # whole storage interface async, including inside the render pipeline and the RQ workers. It is
    # a deployment parameter, not a shop rule, so Rule 4 does not reach it
    # (`docs/decisions/phase-7-decisions.md` D20).
    signed_url_ttl_seconds: int = 900

    # --- Production render pipeline (SPEC §5.8-6 / §6, Phase 4) --------------
    # Directory holding the server-side design-font binaries — the *byte-identical* copies of the
    # frontend bundle's fonts (ADR-001 two-tier split). The render font resolver
    # (app/services/render/fonts.py) verifies each against its DesignFont.file_sha256. Anchored to
    # an absolute path so it resolves regardless of the working directory, like `_ENV_FILE` above.
    #
    # Since phase-7 T12 this is a **cache, pre-warmed at build time** rather than the source of
    # truth: storage is (Q18). It stays checked in and byte-identical to the frontend bundle, which
    # is what §5.8-6 is about, and the resolver still verifies every read against the row's hash.
    render_fonts_dir: str = str(Path(__file__).resolve().parents[2] / "assets" / "fonts")
    # Where the resolver caches a font it had to fetch from storage — a shop-uploaded family, or a
    # seeded one on a host whose bundle is missing. Content-addressed (`<sha256>.font`), so an entry
    # cannot go stale: the filename *is* the hash it is checked against.
    #
    # Deliberately **not** `render_fonts_dir`. That directory is a checked-in mirror of the frontend
    # bundle and must stay immutable — writing runtime downloads into a repo asset directory would
    # blur which bytes are shipped and which were fetched, and would not be writable on a read-only
    # deployment. This one is disposable: delete it and the next resolve refetches.
    render_font_cache_dir: str = str(Path(__file__).resolve().parents[2] / "var" / "font-cache")

    # --- Upload orders (SPEC §9, Phase 7) ------------------------------------
    # Cap on one uploaded artwork file, in bytes. §9 states the default ("max size configurable,
    # default 50 MB"). The AUTHORITY is the `upload.max_bytes` Setting row (Rule 4) so a shop can
    # raise it without a deploy; this is the fallback when no row exists — the same
    # Setting-first/config-fallback shape `resolve_currency` uses for the currency scale.
    upload_max_bytes: int = 50 * 1024 * 1024

    # --- Virus scanning (SPEC §9, Phase-7 T4 / Q7 D15) -----------------------
    # Whether a real scanner is wired. **Off by default, and off means FAIL CLOSED**: the
    # `NullScanner` leaves every asset `virus_scan_status = pending`, and the §9 staff-access gate
    # (`services/virusscan`) refuses on `pending` — so a production box whose flag was never set
    # serves nothing rather than serving unscanned bytes. The local cost is real and deliberate:
    # with this off, no order carrying a customer image can reach production. See deploy/clamav.md.
    virus_scan_enabled: bool = False
    # clamd's unix socket. Debian/Ubuntu's clamav-daemon package puts it here.
    virus_scan_socket: str = "/run/clamav/clamd.ctl"
    # Socket timeout for one INSTREAM round-trip. A 50 MB file through a full signature database is
    # not fast, and this runs in the RQ worker where nobody is waiting.
    virus_scan_timeout_seconds: int = 60
    # INSTREAM chunk size. clamd takes length-prefixed chunks; this is only how they are sliced.
    virus_scan_chunk_bytes: int = 64 * 1024

    # --- Error tracking (SPEC §14, Phase-7 T19 / Q20 D31) -------------------
    # Sentry is **DSN-gated and optional**. Empty (the shipped default) means no error tracker:
    # `core.observability.init_sentry` returns without calling `sentry_sdk.init`, the client stays
    # inert, and the app starts and logs exactly as it does with the key absent. The shop has no
    # Sentry account today, so the structured JSON logs are the tracker (D31, docs/RUNBOOK.md).
    #
    # These are deployment config, not shop rules, so **Rule 4 does not reach them** — the same
    # reasoning already recorded for `signed_url_ttl_seconds` in D20. A DSN is also a credential:
    # it goes in `.env`, never in a `Setting` row the admin API can read back.
    sentry_dsn: str = ""
    # The `environment` tag on every event. Empty falls back to `app_env`, so a deployment that sets
    # only APP_ENV still separates staging from production events rather than mixing them into one
    # unlabelled stream.
    sentry_environment: str = ""
    # Performance-trace sampling. 0.0 = errors only, which is what §14 asks for; tracing is a
    # separate, chattier product and every sampled transaction is a request billed and stored.
    sentry_traces_sample_rate: float = 0.0

    # --- Currency (money as integer minor units — never floats, SPEC §2) ----
    currency_code: str = "LYD"
    # Minor-unit scale factor: 1 LYD = 1000 dirham. Single source of truth for the
    # scale; downstream code reads this, never a hardcoded literal.
    currency_minor_unit_scale: int = 1000

    # --- Internationalisation (SPEC §12) ------------------------------------
    default_locale: str = "ar"

    # --- Frontend / CORS ----------------------------------------------------
    cors_allow_origins: str = "http://localhost:3000"
    next_public_api_base_url: str = "http://localhost:8000"
    # Where the customer-facing site lives — the base of the §8 tokenised proof link that goes out
    # in a notification, and (phase-7 T22) the host of the §14 cache-invalidation webhook. Not
    # derivable from CORS origins (that list may hold several).
    public_web_base_url: str = "http://localhost:3000"

    # --- §14 web cache invalidation (phase-7 T22) ---------------------------
    # Shared secret for ``POST {public_web_base_url}/api/revalidate``, which tells the Next.js
    # tier to drop its cached catalogue pages after an admin edit. **Empty means off** — the same
    # gate shape as ``sentry_dsn`` (D31): dev and the test suite need no configuration, and a
    # deployment opts in by setting this to the value in the frontend's ``REVALIDATE_SECRET``.
    web_revalidate_secret: str = ""
    web_revalidate_timeout_seconds: float = 2.0

    @property
    def cors_origins(self) -> list[str]:
        """Parse the comma-separated ``CORS_ALLOW_ORIGINS`` into a list of origins."""
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]


settings = Settings()
