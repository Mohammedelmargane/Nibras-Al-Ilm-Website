"""Turning stole rows — and frozen order snapshots — into panel geometry (SPEC §5.4, §3, Rule 3).

:mod:`app.core.panels` is pure geometry and knows nothing about the database; the models know
nothing about layout. This is the seam between them, and the **only** place a ``StoleStyle`` row
becomes a set of print areas. Everything downstream (the validator's bounds check, the renderer's
per-panel split, the vinyl stock estimate) takes ``Panel`` objects and never sees a row.

**Two sources, one shape.** A live design is laid out from the stole's current style; a placed order
is laid out from the snapshot frozen into ``OrderItem.design_json`` at checkout. Both produce the
same ``tuple[Panel, ...]``, which is why the render pipeline has no idea which one it is looking at.

**Frozen wins, always (Rule 3).** An order carries its own layout because a design's coordinates are
absolute canvas millimetres and mean nothing without the panel positions they were placed against —
so a shop editing a style, or re-cutting a stole in a different one, must not move ink on an order
that has already been paid for. :func:`layout_from_frozen` also reads the two older snapshot shapes,
because orders placed before each of them exist and must still render.
"""

from __future__ import annotations

from typing import Any

from app.core.panels import (
    DEFAULT_PANEL_GAP_MM,
    CrossAlign,
    LinePolicy,
    Panel,
    PanelRole,
    PanelSpec,
    TextAlign,
    TextOrientation,
    panel_layout,
    uniform_specs,
)
from app.models.configurator import StoleBase, StolePanel, StoleStyle


class StoleLayoutError(Exception):
    """A stole's or an order's panel geometry could not be resolved.

    Raised rather than defaulted: a style with no panels, or a snapshot whose layout cannot be
    read, means we do not know where the customer's ink goes. Guessing a platen would either refuse
    a design that fits or accept one that does not (§13.1 — never silently correct).
    """


def _spec_of(row: StolePanel) -> PanelSpec:
    """One ``stole_panel`` row as a descriptor, with its string columns resolved to the enums.

    A malformed value fails loudly here rather than downstream: these columns are written by the
    seed and the admin API, so a bad one is a configuration error the shop needs to see, not a
    panel that silently lays text out the wrong way.
    """
    try:
        return PanelSpec(
            role=PanelRole(row.role),
            width_mm=float(row.print_area_width_mm),
            height_mm=float(row.print_area_height_mm),
            orientation=TextOrientation(row.orientation),
            line_policy=LinePolicy(row.line_policy),
            default_align=TextAlign(row.default_align),
        )
    except ValueError as exc:  # an unknown enum value in a column
        raise StoleLayoutError(f"stole_panel {row.id}: {exc}") from exc


def specs_of_style(style: StoleStyle) -> tuple[PanelSpec, ...]:
    """A style's panels as descriptors, in ``position`` order."""
    if not style.panels:
        raise StoleLayoutError(f"stole_style {style.code!r} has no panels")
    return tuple(_spec_of(row) for row in style.panels)


def _cross_align(value: str) -> CrossAlign:
    try:
        return CrossAlign(value)
    except ValueError as exc:
        raise StoleLayoutError(f"unknown cross_align {value!r}") from exc


def layout_of_style(style: StoleStyle) -> tuple[Panel, ...]:
    """A style's print areas placed in canvas space."""
    return panel_layout(
        specs_of_style(style),
        gap_mm=float(style.panel_gap_mm),
        cross_align=_cross_align(style.cross_align),
    )


def layout_of_stole(stole: StoleBase) -> tuple[Panel, ...]:
    """The print areas a stole offers — its style's panels (the live, re-editable path)."""
    if stole.style is None:
        raise StoleLayoutError(f"stole_base {stole.id} has no style")
    return layout_of_style(stole.style)


def freeze_style(style: StoleStyle) -> dict[str, Any]:
    """The layout snapshot checkout writes into ``OrderItem.design_json`` (Rule 3).

    Self-contained on purpose: every number the renderer needs is here, so a placed order never
    dereferences a live ``StoleStyle`` row and a later edit to that row cannot move printed ink.
    """
    return {
        "style_code": style.code,
        "panel_gap_mm": style.panel_gap_mm,
        "cross_align": style.cross_align,
        "panels": [
            {
                "role": row.role,
                "print_area_width_mm": row.print_area_width_mm,
                "print_area_height_mm": row.print_area_height_mm,
                "orientation": row.orientation,
                "line_policy": row.line_policy,
                "default_align": row.default_align,
            }
            for row in style.panels
        ],
    }


def layout_from_frozen(design_json: dict) -> tuple[Panel, ...]:
    """The panel geometry of a **placed order**, from its frozen snapshot.

    Reads three snapshot shapes, newest first, because orders exist in all three and every one of
    them must still render:

    1. ``panels`` — a full descriptor list (this revision).
    2. ``print_area_*_mm`` + ``panel_count`` + ``panel_gap_mm`` — uniform panels (2026-08-28).
    3. ``print_area_*_mm`` alone — a single panel, everything before panels existed.

    Shapes 2 and 3 reconstruct through :func:`~app.core.panels.uniform_specs`, which is the
    pre-style geometry exactly: identical tall side strips at the same gap. That is what keeps a
    design placed under an older shape laying out where it was placed.
    """
    panels_raw = design_json.get("panels")
    gap = float(design_json.get("panel_gap_mm") or DEFAULT_PANEL_GAP_MM)

    if isinstance(panels_raw, list) and panels_raw:
        specs: list[PanelSpec] = []
        for entry in panels_raw:
            if not isinstance(entry, dict):
                raise StoleLayoutError("frozen panel entry is not an object")
            try:
                specs.append(
                    PanelSpec(
                        role=PanelRole(str(entry["role"])),
                        width_mm=float(entry["print_area_width_mm"]),
                        height_mm=float(entry["print_area_height_mm"]),
                        orientation=TextOrientation(str(entry["orientation"])),
                        line_policy=LinePolicy(str(entry["line_policy"])),
                        default_align=TextAlign(str(entry["default_align"])),
                    )
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise StoleLayoutError(f"frozen panel is unreadable: {exc}") from exc
        return panel_layout(
            tuple(specs),
            gap_mm=gap,
            cross_align=_cross_align(str(design_json.get("cross_align") or CrossAlign.top.value)),
        )

    width = design_json.get("print_area_width_mm")
    height = design_json.get("print_area_height_mm")
    if width is None or height is None:
        raise StoleLayoutError("frozen design_json carries no panel geometry")
    return panel_layout(
        uniform_specs(
            width_mm=float(width),
            height_mm=float(height),
            panel_count=int(design_json.get("panel_count") or 1),
        ),
        gap_mm=gap,
        # Every pre-style layout was uniform in height, so top and centre agree; naming top keeps
        # this identical to what those orders were laid out with.
        cross_align=CrossAlign.top,
    )
