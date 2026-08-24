"""SVG clip-art sanitiser + normaliser (SPEC §13.6, §5.7, §6, Rules 1/3).

Two halves, matching the two jobs :mod:`app.core.svgclipart` has.

**Safety.** An SVG is an executable document format. Every way one can carry script, load remote
content or blow up a parser is asserted to be *rejected with its own code* — never silently
stripped, because an admin told what to fix repairs the artwork while an admin whose content
vanished ships a mark with a hole in it (§13.1's principle at the admin boundary).

**Geometry.** The normalisation contract every later tier reads is asserted by **re-parsing the
emitted path** with ``fontTools.svgLib.path.parse_path`` (CONVENTIONS §7 — never by eye, and never
by string-matching a ``d`` string whose ``H``/``V`` commands take a single operand).

DB-free: the sanitiser touches no session, so these run without ``nibras_test``.
"""

from __future__ import annotations

import pytest
from app.core.svgclipart import (
    MAX_PATH_CHARS,
    NORMALISED_LONGEST_SIDE_MM,
    ClipArtRejected,
    sanitise_clip_art,
)
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.svgLib.path import parse_path

# The emitted path carries three decimals, so a re-read bound can sit half a micrometre outside
# the exact geometry. Every containment claim below is stated to that precision — it is four orders
# of magnitude finer than anything a press or a cutter can resolve.
_EMITTED_PRECISION_MM = 1e-3


def _svg(body: str, *, attrs: str = 'viewBox="0 0 200 100"') -> bytes:
    return f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}>{body}</svg>'.encode()


def _bounds(path_d: str) -> tuple[float, float, float, float]:
    """The emitted path's real bounding box, read back out of the path itself."""
    pen = BoundsPen(None)
    parse_path(path_d, pen)
    assert pen.bounds is not None
    return pen.bounds


def _contours(path_d: str) -> list[list[tuple[str, tuple]]]:
    """The emitted path re-parsed into per-contour pen operations."""
    recording = RecordingPen()
    parse_path(path_d, recording)
    contours: list[list[tuple[str, tuple]]] = []
    for operator, operands in recording.value:
        if operator == "moveTo":
            contours.append([])
        contours[-1].append((operator, operands))
    return contours


# --- Content sniffing (§13.6) ------------------------------------------------


def test_rejects_non_svg_bytes() -> None:
    # The upload is judged by content; a caller's filename or Content-Type is never consulted.
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(b"this is not an svg")
    assert exc.value.code == "not_svg"


def test_rejects_non_svg_xml() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(b"<html><body/></html>")
    assert exc.value.code == "not_svg"


def test_rejects_undecodable_bytes() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(b"\xff\xfe\x00\x01")
    assert exc.value.code == "not_svg"


def test_accepts_svg_without_a_namespace() -> None:
    # Plenty of drawing tools emit a bare <svg>; the tag is matched with or without the namespace.
    assert sanitise_clip_art(b'<svg viewBox="0 0 10 10"><rect width="10" height="5"/></svg>').path_d


# --- Active content and external references ----------------------------------


def test_rejects_script_element() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg('<script>alert(1)</script><rect width="10" height="10"/>'))
    assert exc.value.code == "active_content"


def test_rejects_foreign_object() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg("<foreignObject><div/></foreignObject>"))
    assert exc.value.code == "active_content"


def test_rejects_event_handler_attribute() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg('<rect width="10" height="10" onload="steal()"/>'))
    assert exc.value.code == "active_content"


def test_rejects_javascript_uri_in_any_attribute() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg('<rect width="10" height="10" fill="url(javascript:x())"/>'))
    assert exc.value.code == "active_content"


def test_rejects_style_element() -> None:
    # CSS can pull in remote resources; the pipeline reads geometry, never presentation.
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg("<style>*{fill:red}</style>"))
    assert exc.value.code == "active_content"


def test_rejects_animation() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg('<rect width="10" height="10"><animate dur="1s"/></rect>'))
    assert exc.value.code == "active_content"


def test_rejects_remote_image() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg('<image href="http://example.com/tracker.png"/>'))
    assert exc.value.code == "external_reference"


def test_rejects_use_reference() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg('<use href="#other"/>'))
    assert exc.value.code == "external_reference"


def test_rejects_xlink_href_on_a_drawable() -> None:
    xlink = 'xmlns:xlink="http://www.w3.org/1999/xlink"'
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(
            f'<svg xmlns="http://www.w3.org/2000/svg" {xlink}>'
            '<path d="M0 0 L10 0 Z" xlink:href="http://example.com/x"/></svg>'.encode()
        )
    assert exc.value.code == "external_reference"


def test_rejects_entity_declaration() -> None:
    # The stdlib parser expands *internal* entities (a billion-laughs vector), so the declaration
    # is refused outright rather than trusted to parser behaviour. No mark needs one.
    bomb = (
        b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aa">]>'
        b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'
    )
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(bomb)
    assert exc.value.code == "entity"


def test_rejects_external_entity_declaration() -> None:
    xxe = (
        b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>'
    )
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(xxe)
    assert exc.value.code == "entity"


# --- Unmanufacturable content ------------------------------------------------


def test_rejects_live_text() -> None:
    # Rule 1: an artefact never carries a live text object. A mark's text must already be outlines.
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg('<text x="0" y="10">Class of 2026</text>'))
    assert exc.value.code == "unsupported_element"


def test_rejects_gradient() -> None:
    # A cut file separates by flat colour (§6); a gradient has no colour to separate on.
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(
            _svg('<defs><linearGradient id="g"/></defs><rect width="10" height="10"/>')
        )
    assert exc.value.code == "unsupported_element"


def test_rejects_artwork_with_no_geometry() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg("<g><title>empty</title></g>"))
    assert exc.value.code == "empty"


def test_rejects_malformed_shape() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg('<circle cx="5" cy="5"/>'))  # no radius
    assert exc.value.code == "invalid_geometry"


def test_rejects_unsupported_transform_function() -> None:
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg('<g transform="ref(svg)"><rect width="10" height="10"/></g>'))
    assert exc.value.code == "invalid_geometry"


def test_rejects_a_path_beyond_the_complexity_cap() -> None:
    # One bound on what a single row can cost every quote that later resolves it.
    points = " ".join(f"{i % 97},{(i * 7) % 89}" for i in range(20_000))
    with pytest.raises(ClipArtRejected) as exc:
        sanitise_clip_art(_svg(f'<polygon points="{points}"/>'))
    assert exc.value.code == "too_complex"
    assert MAX_PATH_CHARS == 100_000


# --- Normalisation -----------------------------------------------------------


def test_normalises_to_origin_and_canonical_longest_side() -> None:
    # The contract every later tier reads: mm units, bbox top-left at (0,0), longest side exactly
    # NORMALISED_LONGEST_SIDE_MM, aspect preserved. Source coordinates are far from the origin.
    art = sanitise_clip_art(_svg('<rect x="400" y="300" width="80" height="40"/>'))
    x_min, y_min, x_max, y_max = _bounds(art.path_d)
    assert (x_min, y_min) == pytest.approx((0.0, 0.0), abs=_EMITTED_PRECISION_MM)
    assert x_max == pytest.approx(NORMALISED_LONGEST_SIDE_MM, abs=0.01)
    assert y_max == pytest.approx(NORMALISED_LONGEST_SIDE_MM / 2, abs=0.01)  # 80:40 preserved


def test_declared_extents_round_up_and_contain_the_ink() -> None:
    # Integers keep the schema float-free; rounding **up** means the declared box can never
    # under-report the ink, which is the safe direction for the bounds check that reads it.
    art = sanitise_clip_art(_svg('<rect x="0" y="0" width="300" height="91"/>'))
    _, _, x_max, y_max = _bounds(art.path_d)
    assert art.view_width_mm == 100
    assert art.view_height_mm == 31 and y_max == pytest.approx(30.333, abs=0.01)
    assert x_max <= art.view_width_mm + _EMITTED_PRECISION_MM
    assert y_max <= art.view_height_mm + _EMITTED_PRECISION_MM


def test_a_circle_stays_a_circle() -> None:
    # The scale is uniform, so aspect is preserved exactly — never squashed to fill an integer box.
    art = sanitise_clip_art(_svg('<circle cx="50" cy="50" r="20"/>'))
    x_min, y_min, x_max, y_max = _bounds(art.path_d)
    assert (x_max - x_min) == pytest.approx(y_max - y_min, abs=0.01)
    assert (art.view_width_mm, art.view_height_mm) == (100, 100)


def test_every_contour_is_closed() -> None:
    # A cutter cuts contours; an open subpath is not a shape. An unclosed source polyline and a
    # closed path must both come out closed.
    art = sanitise_clip_art(
        _svg('<polyline points="0,0 40,0 40,30"/><path d="M60 0 L100 0 L100 30 Z"/>')
    )
    contours = _contours(art.path_d)
    assert len(contours) == 2
    for contour in contours:
        assert contour[-1][0] == "closePath", contour


def test_flattens_nested_group_transforms() -> None:
    # PathBuilder alone handles neither an ancestor <g transform> nor translate/scale/rotate — and
    # a group chain is how every drawing tool exports a mark. Placement must survive flattening.
    #
    # Source: a 10x10 square at (0,0), translated to (100,50) then scaled x3 -> 30x30 at (100,50).
    # A second 10x10 square sits at (0,0) untransformed, so the artwork spans (0,0)..(130,80):
    # 130 wide, 80 tall -> the square's own share of the normalised 100 mm is 30/130.
    art = sanitise_clip_art(
        _svg(
            '<g transform="translate(100,50)"><g transform="scale(3)">'
            '<rect width="10" height="10"/></g></g>'
            '<rect width="10" height="10"/>'
        )
    )
    scale = NORMALISED_LONGEST_SIDE_MM / 130
    contours = _contours(art.path_d)
    assert len(contours) == 2
    moved = min(contours, key=lambda c: c[0][1][0][0] + c[0][1][0][1])
    placed = max(contours, key=lambda c: c[0][1][0][0] + c[0][1][0][1])
    assert moved[0][1][0] == pytest.approx((0.0, 0.0), abs=0.01)
    assert placed[0][1][0] == pytest.approx((100 * scale, 50 * scale), abs=0.01)
    x_min, y_min, x_max, y_max = _bounds(art.path_d)
    assert (x_max - x_min, y_max - y_min) == pytest.approx((100.0, 80 * scale), abs=0.01)


def test_flattens_a_rotation_about_a_point() -> None:
    # rotate(a cx cy) is the three-operand form; rotating a square 90° about its own centre must
    # leave it where it was.
    plain = sanitise_clip_art(_svg('<rect x="10" y="10" width="40" height="40"/>'))
    rotated = sanitise_clip_art(
        _svg('<g transform="rotate(90 30 30)"><rect x="10" y="10" width="40" height="40"/></g>')
    )
    assert _bounds(rotated.path_d) == pytest.approx(_bounds(plain.path_d), abs=0.01)


def test_basic_shapes_all_become_paths() -> None:
    art = sanitise_clip_art(
        _svg(
            '<rect width="20" height="20"/><circle cx="40" cy="10" r="8"/>'
            '<ellipse cx="70" cy="10" rx="10" ry="5"/><polygon points="90,0 110,0 100,20"/>'
            '<line x1="120" y1="0" x2="140" y2="20"/>'
        )
    )
    assert len(_contours(art.path_d)) == 5


def test_same_artwork_at_different_source_scales_shares_a_hash() -> None:
    # The content hash identifies the *mark*, the role file_sha256 plays for a font binary: the
    # same drawing exported at any scale normalises to the same geometry and so the same hash.
    small = sanitise_clip_art(_svg('<path d="M0 0 L40 0 L40 20 Z"/>', attrs='viewBox="0 0 40 20"'))
    large = sanitise_clip_art(
        _svg('<path d="M0 0 L400 0 L400 200 Z"/>', attrs='viewBox="0 0 400 200"')
    )
    assert small.path_d == large.path_d
    assert small.content_sha256 == large.content_sha256
    assert len(small.content_sha256) == 64


def test_hash_changes_with_the_geometry() -> None:
    triangle = sanitise_clip_art(_svg('<path d="M0 0 L40 0 L40 20 Z"/>'))
    square = sanitise_clip_art(_svg('<rect width="40" height="20"/>'))
    assert triangle.content_sha256 != square.content_sha256


def test_source_units_do_not_change_the_result() -> None:
    # Declared width/height only ever influenced aspect ratio: normalisation is canonical, so an
    # admin never has to author physical dimensions in their drawing tool.
    in_mm = sanitise_clip_art(
        _svg('<rect width="40" height="20"/>', attrs='width="40mm" height="20mm"')
    )
    in_px = sanitise_clip_art(
        _svg('<rect width="40" height="20"/>', attrs='width="1024" height="512"')
    )
    assert in_mm.path_d == in_px.path_d
    assert (in_mm.view_width_mm, in_mm.view_height_mm) == (100, 50)
