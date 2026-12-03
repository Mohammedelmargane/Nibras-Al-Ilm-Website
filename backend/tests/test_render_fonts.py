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
from app.core.storage import get_storage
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

# Resolved once, at import: the default bundle directory, before any test repoints it.
FONTS_DIR = Path(settings.render_fonts_dir)
# A second real binary, for the "storage holds a font, but not *this* font" case.
AMIRI_BYTES = (FONTS_DIR / "amiri.woff2").read_bytes()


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


# --- Storage-resolved fonts (phase-7 T12, Q18) ------------------------------
#
# Storage is the source of truth; the two directories above are caches. These cover the path a
# **shop-uploaded** family takes — one the shipped bundle has never heard of, which until T12
# resolved for no server tier at all and failed every quote with `design.font_unavailable`.

TAJAWAL_BYTES = (FONTS_DIR / "tajawal.woff2").read_bytes()
TAJAWAL_SHA = SEED_FONT_HASHES["Tajawal"]

# The shape `POST /admin/configurator/fonts` writes: a uuid key under the `fonts/` prefix, whose
# name says nothing about the family — which is exactly why the key has to be recorded on the row.
UPLOADED_KEY = "fonts/3f9c1a7be25d4a08b1c6e0d2f4a75b93.woff2"


def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Empty bundle + cache directories and a fresh storage root, so only storage can answer."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    cache = tmp_path / "cache"
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path / "storage"))
    monkeypatch.setattr(settings, "render_fonts_dir", str(bundle))
    monkeypatch.setattr(settings, "render_font_cache_dir", str(cache))
    return bundle, cache


def _uploaded_row(
    sha256: str | None = TAJAWAL_SHA, *, key: str | None = UPLOADED_KEY
) -> DesignFont:
    """A `DesignFont` as the admin upload writes it — a storage key, not a bundled family name."""
    return DesignFont(
        family_name="Nibras Kufi",
        supports_arabic=True,
        file_path=f"http://localhost:8000/media/{key}",
        storage_key=key,
        file_sha256=sha256,
    )


def test_storage_only_font_resolves_and_is_cached_by_its_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _bundle, cache = _isolated(tmp_path, monkeypatch)
    get_storage().save(UPLOADED_KEY, TAJAWAL_BYTES, content_type="font/woff2")

    resolved = resolve_design_font(_uploaded_row())

    assert resolved.data == TAJAWAL_BYTES
    assert resolved.sha256 == TAJAWAL_SHA
    assert resolved.supports_arabic is True
    # Content-addressed: the cache entry's name is the hash it is checked against.
    assert (cache / f"{TAJAWAL_SHA}.font").read_bytes() == TAJAWAL_BYTES
    # And it still yields the sfnt the harfbuzz tier shapes from.
    assert sniff_font(resolved.sfnt_bytes()) == ("font/ttf", "ttf")


def test_cached_font_resolves_with_the_storage_object_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The cache is a cache: once it holds the binary, resolving must not need storage again.
    _bundle, _cache = _isolated(tmp_path, monkeypatch)
    storage = get_storage()
    storage.save(UPLOADED_KEY, TAJAWAL_BYTES, content_type="font/woff2")
    resolve_design_font(_uploaded_row())

    storage.delete(UPLOADED_KEY)

    assert resolve_design_font(_uploaded_row()).data == TAJAWAL_BYTES


def test_poisoned_cache_entry_is_discarded_and_refetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A cache entry that is not what its filename claims is a cache miss, never an answer: the
    # resolver refetches and overwrites rather than shaping from a swapped binary (§5.8-6).
    _bundle, cache = _isolated(tmp_path, monkeypatch)
    get_storage().save(UPLOADED_KEY, TAJAWAL_BYTES, content_type="font/woff2")
    cache.mkdir(parents=True)
    (cache / f"{TAJAWAL_SHA}.font").write_bytes(b"wOF2" + b"not the font this hash names")

    resolved = resolve_design_font(_uploaded_row())

    assert resolved.data == TAJAWAL_BYTES
    assert (cache / f"{TAJAWAL_SHA}.font").read_bytes() == TAJAWAL_BYTES


def test_storage_hash_mismatch_raises_and_caches_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Loud at the source of truth: there is nothing further to fall back to, and a font that
    # resolved to different bytes than the row records would print wrong (Rule 1).
    _bundle, cache = _isolated(tmp_path, monkeypatch)
    get_storage().save(UPLOADED_KEY, AMIRI_BYTES, content_type="font/woff2")

    with pytest.raises(FontResolutionError, match="hash mismatch"):
        resolve_design_font(_uploaded_row())

    assert not cache.exists() or not list(cache.iterdir())


def test_storage_non_font_content_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _bundle, _cache = _isolated(tmp_path, monkeypatch)
    get_storage().save(UPLOADED_KEY, b"this is plainly not a font")

    with pytest.raises(FontResolutionError, match="not a recognised font"):
        resolve_design_font(_uploaded_row())


def test_missing_storage_object_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolated(tmp_path, monkeypatch)

    with pytest.raises(FontResolutionError, match="not found"):
        resolve_design_font(_uploaded_row())


def test_row_without_a_storage_key_stays_bundle_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A row predating the T12 migration has no key: it resolves from the shipped bundle exactly as
    # before, and fails there rather than reaching for storage.
    _isolated(tmp_path, monkeypatch)
    get_storage().save(UPLOADED_KEY, TAJAWAL_BYTES, content_type="font/woff2")

    with pytest.raises(FontResolutionError, match="not found"):
        resolve_design_font(_uploaded_row(key=None))


def test_bundled_family_resolves_without_touching_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The seeded four never leave the shipped bundle: it is checked first, so the hot path costs
    # one file read and no storage round-trip even though the row carries a key.
    _bundle, cache = _isolated(tmp_path, monkeypatch)
    (_bundle / "tajawal.woff2").write_bytes(TAJAWAL_BYTES)
    row = DesignFont(
        family_name="Tajawal",
        supports_arabic=True,
        file_path="http://localhost:8000/media/fonts/tajawal.woff2",
        storage_key="fonts/tajawal.woff2",  # nothing is stored under it
        file_sha256=TAJAWAL_SHA,
    )

    resolved = resolve_design_font(row)

    assert resolved.path == _bundle / "tajawal.woff2"
    assert not cache.exists()
