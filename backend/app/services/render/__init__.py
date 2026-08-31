"""Server-side production render pipeline (SPEC §6, Phase 4).

Renders the manufacturing artefacts — sublimation PDF, vinyl cut SVGs, weeding guide, proof PDF,
job sheet — server-side from the *frozen* ``OrderItem.design_json`` snapshot (Rule 1: a browser
``canvas.toJSON()`` is never a print file; the artefact is rendered at true physical dimensions).

T4 lays the foundation: the byte-identical server-side design fonts and the resolver that verifies
them (:mod:`app.services.render.fonts`). T5 adds the core primitive — harfbuzz shaping → glyph
outlines (:mod:`app.services.render.shaping`). T6 reconstructs a whole frozen ``canvas_json`` as
outline geometry at true millimetres (:mod:`app.services.render.scene`) — the shared scene every
output family (T7-T9) consumes. T7 renders the first of those families: the sublimation transfer
PDF (:mod:`app.services.render.sublimation`) — true size + bleed, mirrored, colour-corrected. T8
renders the second: the per-colour vinyl cut files + weeding guide
(:mod:`app.services.render.vinyl`). T9 renders the two documents people read — the bilingual
customer proof (:mod:`app.services.render.proof`) and the press operator's job sheet
(:mod:`app.services.render.jobsheet`), built from the same outline pipeline so their Arabic is
correct.
"""

from __future__ import annotations

from app.services.render.document import OrderFacts
from app.services.render.fonts import (
    FontResolutionError,
    ResolvedFont,
    resolve_design_font,
    resolve_font,
)
from app.services.render.index_sheet import IndexUnit, render_master_index_pdf
from app.services.render.jobsheet import render_job_sheet_pdf
from app.services.render.proof import render_proof_pdf
from app.services.render.scene import (
    Scene,
    SceneError,
    ScenePath,
    build_scene,
)
from app.services.render.shaping import (
    ShapedText,
    TextExtent,
    shape_text,
    text_extent,
)
from app.services.render.sublimation import (
    ColorCorrection,
    SublimationProfile,
    load_sublimation_profile,
    render_sublimation_pdf,
)
from app.services.render.vinyl import (
    VinylCutFile,
    VinylProfile,
    load_vinyl_profile,
    render_vinyl_cut_files,
    render_weeding_guide_pdf,
)

__all__ = [
    "ColorCorrection",
    "FontResolutionError",
    "IndexUnit",
    "OrderFacts",
    "ResolvedFont",
    "Scene",
    "SceneError",
    "ScenePath",
    "ShapedText",
    "SublimationProfile",
    "TextExtent",
    "VinylCutFile",
    "VinylProfile",
    "build_scene",
    "load_sublimation_profile",
    "load_vinyl_profile",
    "render_job_sheet_pdf",
    "render_master_index_pdf",
    "render_proof_pdf",
    "render_sublimation_pdf",
    "render_vinyl_cut_files",
    "render_weeding_guide_pdf",
    "resolve_design_font",
    "resolve_font",
    "shape_text",
    "text_extent",
]
