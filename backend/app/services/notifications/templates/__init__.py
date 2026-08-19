"""Backend-owned bilingual notification templates (SPEC §10/§12, Q4).

Templates are **data, not code** (Rule 4/5): the Arabic-primary and English strings live in the
sibling ``ar.json`` / ``en.json`` files, keyed by template name, and are chosen by the customer's
language preference. This mirrors the frontend "strings in message files, no literals" rule on the
server side, but is a separate source — next-intl is a different runtime and not reachable here.

Resolution is graceful (§12): a template missing in the requested locale falls back to the Arabic
default; a template missing in *every* locale raises :class:`UnknownTemplate`. Interpolation is
forgiving too — an absent context key renders as an empty string rather than crashing a send.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from app.core.config import settings

_TEMPLATES_DIR = Path(__file__).resolve().parent


class UnknownTemplate(KeyError):
    """The requested template name exists in no locale."""


class _SafeFormatDict(dict):
    """``str.format_map`` mapping that renders a missing placeholder as empty, never ``KeyError``.

    A template may reference an optional field (e.g. ``{waybill_number}`` for a not-yet-shipped
    order); a missing value should degrade gracefully rather than break the notification.
    """

    def __missing__(self, key: str) -> str:  # noqa: D105 - dict protocol
        return ""


def _load(locale: str) -> dict[str, dict[str, str]]:
    """Load and parse one locale's template file. Missing file → empty (no templates for it)."""
    path = _TEMPLATES_DIR / f"{locale}.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


# Loaded once at import; the template set is static data shipped with the code.
_TEMPLATES: dict[str, dict[str, dict[str, str]]] = {
    locale: _load(locale) for locale in ("ar", "en")
}


def _resolve(template: str, locale: str) -> dict[str, str]:
    """Return the ``{subject, body}`` for ``template`` in ``locale``, else the default locale."""
    for candidate in (locale, settings.default_locale):
        entry = _TEMPLATES.get(candidate, {}).get(template)
        if entry is not None:
            return entry
    raise UnknownTemplate(template)


def render(template: str, locale: str, context: Mapping[str, Any]) -> tuple[str, str]:
    """Render ``template`` in ``locale`` with ``context`` → ``(subject, body)``.

    Falls back to the Arabic default locale when the template is absent in ``locale`` (§12), and
    raises :class:`UnknownTemplate` when it is absent everywhere. Placeholders are ``str.format``
    fields; a missing context key renders empty.
    """
    entry = _resolve(template, locale)
    safe = _SafeFormatDict(context)
    subject = entry.get("subject", "").format_map(safe)
    body = entry.get("body", "").format_map(safe)
    return subject, body


__all__ = ["UnknownTemplate", "render"]
