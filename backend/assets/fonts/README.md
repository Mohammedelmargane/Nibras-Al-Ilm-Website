# Server-side design fonts (production render pipeline)

These are the **server tier of the two-tier Arabic architecture** (SPEC §5.5 / ADR-001, §5.8 item
6): the *byte-identical* copies of the pinned `DesignFont` binaries the browser editor shapes with
(`frontend/public/fonts/*.woff2`). From Phase 4 the server-side harfbuzz pipeline shapes and outlines
text from **these bytes**, so they must stay identical to the frontend copies — a version mismatch
between the two tiers produces shaping differences that are invisible until the print is wrong.

Each file's sha256 equals its `DesignFont.file_sha256` (seeded in `backend/scripts/seed.py`); the
resolver `app/services/render/fonts.py` verifies every binary against that hash on load and **raises
loudly** on a mismatch or a missing file — a tampered/absent font never silently falls through.

## Files

| File | Family (`DesignFont.family_name`) | Arabic | License |
|------|-----------------------------------|:------:|---------|
| `cairo.woff2`   | Cairo   | yes | SIL OFL 1.1 |
| `amiri.woff2`   | Amiri   | yes | SIL OFL 1.1 |
| `tajawal.woff2` | Tajawal | yes | SIL OFL 1.1 |
| `roboto.woff2`  | Roboto  | no  | SIL OFL 1.1 |

## WOFF2 and harfbuzz

The shipped binaries are WOFF2 (the byte-identical frontend format). `uharfbuzz` cannot decode WOFF2
glyph tables directly (it shapes every glyph as `.notdef`), so the resolver decompresses each binary
to a plain sfnt in-memory (`fontTools`, lossless — same outlines) via `ResolvedFont.sfnt_bytes()`,
which the T5 shaper feeds to harfbuzz. The *shipped* artefact stays WOFF2 to preserve the §5.8-6
byte-identity guarantee; the sfnt view is a runtime detail, never persisted.

## Provenance and licensing

Mirror of `frontend/public/fonts/` — see that directory's `README.md` for full provenance (sourced
from `google/fonts`, instanced to the Regular master, converted TTF→WOFF2 with no subsetting) and the
SIL OFL 1.1 licensing (the copyright + license travel inside each binary's `name` table per OFL §2).
To replace a binary, regenerate it there, copy it here, and re-record its sha256 in `seed.py` — the
two copies and the seeded hash must always agree.
