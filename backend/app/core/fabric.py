"""Shared reader for Fabric.js canvas-JSON objects (SPEC §5.3/§5.8, Rule 3).

One home for *how a server module reads a serialized Fabric object*, used by **both** the design
validator (``services/design_validation``) and the production renderer
(``services/render/scene``). The two must never drift on what counts as a text object or on how a
malformed numeric property is treated: the validator decides whether a design is accepted, the
renderer decides what gets printed, and a disagreement between them means an accepted design that
renders wrong. This mirrors the §5.8 item 7 principle already applied to Arabic detection
(:mod:`app.core.arabic`) — one shared utility, not an inline copy in each module.

Deliberately dependency-free (no ORM, no render stack) so either tier can import it.

Fabric v6 serializes ``type`` as the class name (``"Textbox"``); v5 emitted ``"textbox"``. Both are
matched case-insensitively so a canvas frozen by either version reads the same.
"""

from __future__ import annotations

from typing import Any

# Fabric text-object type tags, lowercased. Phase 3 ships text objects only (§15); clip art and
# images arrive in Phase 5 and get their own handling then.
TEXT_TYPES = frozenset({"textbox", "text", "i-text", "itext"})


def object_type(obj: dict[str, Any]) -> str:
    """Return an object's Fabric ``type`` tag, lowercased (``""`` when absent)."""
    return str(obj.get("type", "")).lower()


def is_text(obj: dict[str, Any]) -> bool:
    """Return whether a serialized Fabric object is a text object."""
    return object_type(obj) in TEXT_TYPES


def fnum(obj: dict[str, Any], key: str, default: float = 0.0) -> float:
    """Read a numeric Fabric property tolerantly (missing/malformed → ``default``).

    Client canvas JSON is never trusted (Rule 3): a property that is absent, ``null`` or a
    non-numeric string falls back to the caller's default rather than raising.
    """
    value = obj.get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
