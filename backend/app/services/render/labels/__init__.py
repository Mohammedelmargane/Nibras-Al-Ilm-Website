"""Bilingual copy for the production documents (SPEC §6/§12, Rules 4/5).

Every word printed on the proof and the job sheet lives in the sibling ``ar.json`` / ``en.json``
files, keyed by a flat label key — **no user-facing copy inline in Python**, the same rule the
notification templates follow (CONVENTIONS §3). The shop can reword "طريقة الطباعة" or "Print
method" without touching the renderer.

Both documents are bilingual (Rule 5), so the caller resolves each key in *both* locales rather than
picking one. Resolution is graceful (§12): a key missing from a locale falls back to the default
locale, and a key missing everywhere raises :class:`UnknownLabel` — loudly, because a blank label on
a customer's approval document is worse than a crash in a render job.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.core.config import settings

_LABELS_DIR = Path(__file__).resolve().parent
LOCALES = ("ar", "en")


class UnknownLabel(KeyError):
    """The requested label key exists in no locale."""


def _load(locale: str) -> dict[str, str]:
    path = _LABELS_DIR / f"{locale}.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


# Loaded once at import: static data shipped with the code, like the notification templates.
_LABELS: dict[str, dict[str, str]] = {locale: _load(locale) for locale in LOCALES}


def label(key: str, locale: str) -> str:
    """Return the label for ``key`` in ``locale``, falling back to the default locale (§12)."""
    for candidate in (locale, settings.default_locale):
        value = _LABELS.get(candidate, {}).get(key)
        if value:
            return value
    raise UnknownLabel(key)


def bilingual(key: str) -> tuple[str, str]:
    """Return ``(arabic, english)`` for ``key`` — the pair both documents print."""
    return label(key, "ar"), label(key, "en")


__all__ = ["LOCALES", "UnknownLabel", "bilingual", "label"]
