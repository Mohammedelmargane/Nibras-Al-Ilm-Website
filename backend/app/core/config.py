"""Application settings.

This module is the *only* place that reads process environment / ``.env`` (CONVENTIONS
§3). Everything else imports the ``settings`` singleton. Values come from ``.env`` (see
``.env.example`` for every documented key); dev-friendly defaults let tests and a bare
checkout instantiate ``Settings()`` without a populated ``.env``.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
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

    # --- Redis --------------------------------------------------------------
    redis_url: str = "redis://localhost:6379/0"

    # --- Storage (StorageBackend abstraction, SPEC §1/§13.3) ----------------
    storage_backend: str = "local"
    storage_local_root: str = "./storage"
    storage_local_base_url: str = "http://localhost:8000/media"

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

    @property
    def cors_origins(self) -> list[str]:
        """Parse the comma-separated ``CORS_ALLOW_ORIGINS`` into a list of origins."""
        return [origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()]


settings = Settings()
