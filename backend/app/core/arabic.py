"""Shared Arabic-detection utility (SPEC §5.8 item 7).

One function, used by **both** the server-side design validator (§13.1 / §5.8) and — as its
frontend twin in T7 — the configurator's UI gating. §5.8 is explicit that Arabic detection is a
single shared utility, "not an inline regex repeated in five places," because the two tiers must
agree on *when* the Arabic text constraints apply (uniform styling, ``charSpacing = 0``, no
justify, no path). Keeping it here, with a documented block list, is what lets the frontend mirror
match exactly.

The blocks below cover the Arabic script a customer can type or that Fabric may emit: Arabic,
Arabic Supplement, Arabic Extended-A, and the Arabic Presentation Forms A/B. A string with any
character in these ranges "contains Arabic"; Latin, Western/Arabic-Indic digits alone, and
punctuation do not.
"""

from __future__ import annotations

import re

# (first, last) inclusive code-point ranges of the Arabic script blocks — declared as integers so
# the source is unambiguous (no literal glyphs) and the T7 frontend twin can mirror the same list.
_ARABIC_BLOCKS: tuple[tuple[int, int], ...] = (
    (0x0600, 0x06FF),  # Arabic
    (0x0750, 0x077F),  # Arabic Supplement
    (0x08A0, 0x08FF),  # Arabic Extended-A
    (0xFB50, 0xFDFF),  # Arabic Presentation Forms-A
    (0xFE70, 0xFEFF),  # Arabic Presentation Forms-B
)

_ARABIC_PATTERN = re.compile(
    "[" + "".join(f"{chr(lo)}-{chr(hi)}" for lo, hi in _ARABIC_BLOCKS) + "]"
)


def contains_arabic(text: str) -> bool:
    """Return whether ``text`` contains any Arabic-script character (SPEC §5.8 item 7)."""
    return _ARABIC_PATTERN.search(text) is not None
