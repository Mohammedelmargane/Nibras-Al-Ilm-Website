"""Shared Arabic-detection utility (SPEC §5.8 item 7).

Pure unit tests (no DB) for ``core.arabic.contains_arabic`` — the single detection function used by
both the server-side design validator (§13.1) and its T7 frontend twin. These cases *are* the
detection contract the two tiers must agree on: any Arabic-script character (including the
presentation forms Fabric may emit) counts; Latin, digits alone, and punctuation do not.
"""

from __future__ import annotations

import pytest
from app.core.arabic import contains_arabic


@pytest.mark.parametrize(
    "text",
    [
        "مبروك",  # Arabic block
        "التسامي",
        "مبروك التخرج 2024",  # mixed Arabic + Latin digits
        "Hello مرحبا",  # mixed Latin + Arabic
        "ﻻ",  # Arabic Presentation Forms-B (lam-alef ligature)
        "ﷺ",  # Arabic Presentation Forms-A
    ],
)
def test_detects_arabic(text: str) -> None:
    assert contains_arabic(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Graduation 2024",
        "Hello, World!",
        "12345",
        "!?.,-—",
        "café",  # accented Latin, not Arabic
    ],
)
def test_rejects_non_arabic(text: str) -> None:
    assert contains_arabic(text) is False
