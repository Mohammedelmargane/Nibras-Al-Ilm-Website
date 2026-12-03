# Design fonts (configurator / print)

These are the **pinned `DesignFont` binaries** the stole configurator shapes text with in the
browser editor, and — from Phase 4 — the *same bytes* the server-side harfbuzz pipeline shapes and
outlines from (SPEC §5.5 / ADR-001, §5.8 item 6). They are **not** the site-chrome fonts: those are
self-hosted by `next/font` in `frontend/app/fonts.ts`. Do not CDN-load these at runtime and do not
replace a binary without updating the recorded hash — a version mismatch between the two tiers
produces shaping differences that are invisible until the print is wrong.

## Files

| File | Family (`DesignFont.family_name`) | Arabic | License | Copyright |
|------|-----------------------------------|:------:|---------|-----------|
| `cairo.woff2`   | Cairo   | yes | SIL OFL 1.1 | Copyright 2009 The Cairo Project Authors |
| `amiri.woff2`   | Amiri   | yes | SIL OFL 1.1 | Copyright 2010–2022 The Amiri Project Authors |
| `tajawal.woff2` | Tajawal | yes | SIL OFL 1.1 | © 2017 Boutros International |
| `roboto.woff2`  | Roboto  | no  | SIL OFL 1.1 | Copyright 2011 The Roboto Project Authors |

`family_name`, `supports_arabic` and the sha256 of each file are recorded in the seeded
`DesignFont` rows (`backend/scripts/seed.py`); the loader that registers them as canvas `FontFace`s
is `frontend/lib/fonts/design-fonts.ts`.

## Licensing

All four families are licensed under the **SIL Open Font License, Version 1.1**. Per OFL §2, the
copyright notice and the full license travel with each binary as machine-readable metadata in its
`name` table — copyright (nameID 0), the license description (nameID 13) and the license URL
(nameID 14). The canonical license text is at <https://openfontlicense.org/>. No separate license
file is bundled because the requirement is already met inside every `.woff2`.

## Provenance

Sourced from the [`google/fonts`](https://github.com/google/fonts) repository (the `ofl/<family>`
directories). Cairo and Roboto are shipped upstream as variable fonts; they were instanced to the
Regular master (`wght=400`, plus `slnt=0` / `wdth=100`) before conversion. Amiri and Tajawal ship
as static Regular. Each was converted from TTF to WOFF2 with `fontTools` (no subsetting — full
Arabic + Latin coverage is retained so any customer string prints identically to the editor
preview). To reproduce a binary, re-instance the upstream Regular master and re-save with
`flavor="woff2"`, then confirm the sha256 matches the seeded `DesignFont` row.
