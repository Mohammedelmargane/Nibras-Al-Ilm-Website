"""Settings loading and derived values."""

from __future__ import annotations

from app.core.config import Settings


def test_defaults_load_without_env() -> None:
    s = Settings(_env_file=None)
    assert s.app_env == "development"
    assert s.default_locale == "ar"
    assert s.currency_code == "LYD"
    # Scale factor is the single source of truth for money precision (SPEC §2).
    assert s.currency_minor_unit_scale == 1000


def test_cors_origins_splits_and_trims() -> None:
    s = Settings(_env_file=None, cors_allow_origins="http://a.test, http://b.test ,")
    assert s.cors_origins == ["http://a.test", "http://b.test"]
