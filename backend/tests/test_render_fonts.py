"""Server-side design-font resolver (SPEC §5.8 item 6 / §6, Phase-4 T4).

DB-free unit tests. The pinned server binaries must be byte-identical to the frontend bundle
(ADR-001 two-tier split): every one is verified against its ``DesignFont.file_sha256`` and a
tampered/missing/non-font binary raises loudly. The resolver also yields the decompressed sfnt the
harfbuzz tier (T5) needs — proven here by a stack-wiring smoke that shaping produces real glyphs.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
import uharfbuzz as hb
from app.core.config import settings
from app.core.fonttype import sniff_font
from app.models import DesignFont
from app.services.render.fonts import (
    FontResolutionError,
    ResolvedFont,
    resolve_design_font,
    resolve_font,
)
from fontTools.ttLib import TTFont

# The sha256 of each shipped server binary. Must equal the seed's ``file_hashes`` and the seeded
# ``DesignFont.file_sha256`` (a font's two-tier identity is its hash, §5.8-6). ``test_seed`` guards
# the DB-row side; this guards the on-disk server binary.
SEED_FONT_HASHES: dict[str, str] = {
    "Cairo": "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5",
    "Amiri": "8f4a9e621ca328439dfe83e25ac9016f7e5b56a497512fd83da14b82f5401747",
    "Tajawal": "16d0f64bf7276f9d1dabe6a37ab7f01dcad1e931fb1db8406cb140f17499af9e",
    "Roboto": "e899ddffc224cb5db4f6c31eb9e3f08adf691a02c0284d2ccad853cce619d138",
}
ARABIC_FAMILIES = ("Cairo", "Amiri", "Tajawal")

FONTS_DIR = Path(settings.render_fonts_dir)


@pytest.mark.parametrize(("family", "expected"), SEED_FONT_HASHES.items())
def test_resolves_shipped_binary_with_matching_hash(family: str, expected: str) -> None:
    resolved = resolve_font(family, expected)

    assert isinstance(resolved, ResolvedFont)
    assert resolved.family_name == family
    assert resolved.sha256 == expected
    assert resolved.path == FONTS_DIR / f"{family.lower()}.woff2"
    # The shipped binary is the byte-identical WOFF2 (content-sniffed, not by extension).
    assert sniff_font(resolved.data) == ("font/woff2", "woff2")


def test_tampered_binary_raises(tmp_path: Path) -> None:
    # A file with the WOFF2 signature (so it passes the font sniff) but the wrong bytes → the hash
    # check must reject it: a swapped font never renders silently.
    (tmp_path / "amiri.woff2").write_bytes(b"wOF2" + b"tampered-content")

    with pytest.raises(FontResolutionError, match="hash mismatch"):
        resolve_font("Amiri", SEED_FONT_HASHES["Amiri"], fonts_dir=tmp_path)


def test_missing_binary_raises(tmp_path: Path) -> None:
    with pytest.raises(FontResolutionError, match="not found"):
        resolve_font("Amiri", SEED_FONT_HASHES["Amiri"], fonts_dir=tmp_path)


def test_non_font_content_raises(tmp_path: Path) -> None:
    (tmp_path / "amiri.woff2").write_bytes(b"this is plainly not a font")

    with pytest.raises(FontResolutionError, match="not a recognised font"):
        resolve_font("Amiri", SEED_FONT_HASHES["Amiri"], fonts_dir=tmp_path)


@pytest.mark.parametrize(("family", "expected"), SEED_FONT_HASHES.items())
def test_sfnt_bytes_is_a_valid_reopenable_sfnt(family: str, expected: str) -> None:
    resolved = resolve_font(family, expected)
    sfnt = resolved.sfnt_bytes()

    # uharfbuzz cannot decode WOFF2 glyphs; the resolver hands the harfbuzz tier a plain sfnt.
    assert sniff_font(sfnt) == ("font/ttf", "ttf")
    # fontTools reopens it and the glyph inventory survives the lossless woff2 -> sfnt round-trip.
    reopened = TTFont(io.BytesIO(sfnt))
    original = TTFont(io.BytesIO(resolved.data))
    assert reopened["maxp"].numGlyphs == original["maxp"].numGlyphs
    # Memoised — same object on the second call.
    assert resolved.sfnt_bytes() is sfnt


@pytest.mark.parametrize("family", ARABIC_FAMILIES)
def test_sfnt_shapes_arabic_to_real_glyphs(family: str) -> None:
    # Stack-wiring smoke: the shipped binary + woff2->sfnt decompression + uharfbuzz produce real
    # glyphs for Arabic. (Shaping straight from WOFF2 yields all-.notdef — the reason for the sfnt.)
    resolved = resolve_font(family, SEED_FONT_HASHES[family])
    font = hb.Font(hb.Face(hb.Blob(resolved.sfnt_bytes())))

    buf = hb.Buffer()
    buf.add_str("الله")
    buf.guess_segment_properties()
    hb.shape(font, buf)

    glyph_ids = [g.codepoint for g in buf.glyph_infos]
    assert glyph_ids  # something was shaped
    assert all(gid != 0 for gid in glyph_ids)  # no .notdef — real glyph coverage


def test_resolve_design_font_carries_supports_arabic() -> None:
    row = DesignFont(
        family_name="Amiri",
        supports_arabic=True,
        file_path="media/fonts/amiri.woff2",
        file_sha256=SEED_FONT_HASHES["Amiri"],
    )

    resolved = resolve_design_font(row)

    assert resolved.supports_arabic is True
    assert resolved.sha256 == SEED_FONT_HASHES["Amiri"]


def test_resolve_design_font_without_hash_raises() -> None:
    row = DesignFont(
        family_name="Amiri",
        supports_arabic=True,
        file_path="media/fonts/amiri.woff2",
        file_sha256=None,
    )

    with pytest.raises(FontResolutionError, match="no recorded file_sha256"):
        resolve_design_font(row)
