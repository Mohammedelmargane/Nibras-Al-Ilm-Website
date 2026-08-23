"""Server-side production render pipeline (SPEC §6, Phase 4).

Renders the manufacturing artefacts — sublimation PDF, vinyl cut SVGs, weeding guide, proof PDF,
job sheet — server-side from the *frozen* ``OrderItem.design_json`` snapshot (Rule 1: a browser
``canvas.toJSON()`` is never a print file; the artefact is rendered at true physical dimensions).

T4 lays the foundation: the byte-identical server-side design fonts and the resolver that verifies
them (:mod:`app.services.render.fonts`). Shaping → glyph outlines (T5), the SVG scene (T6) and the
output families (T7-T9) build on top.
"""

from __future__ import annotations

from app.services.render.fonts import (
    FontResolutionError,
    ResolvedFont,
    resolve_design_font,
    resolve_font,
)

__all__ = [
    "FontResolutionError",
    "ResolvedFont",
    "resolve_design_font",
    "resolve_font",
]
