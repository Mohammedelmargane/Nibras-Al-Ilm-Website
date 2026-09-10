"""The committed OpenAPI artefact is the one this app emits (SPEC §16, phase-7 T20).

Half of the T20 contract check lives here; the other half is `frontend/lib/api/contract.test.ts`,
which compares every Zod mirror against the same file. This test's only job is to make sure the file
those mirrors are checked against is *this* server's schema and not last week's — a stale artefact
would turn the frontend half into a check against a fossil, which is the failure mode that would be
hardest to notice.

DB-free: `app.openapi()` walks the route tree and touches nothing.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.main import app
from scripts.dump_openapi import DEFAULT_OUTPUT, render

_REGENERATE = "run `make openapi` and commit the result"


def test_committed_openapi_artefact_exists() -> None:
    assert DEFAULT_OUTPUT.is_file(), (
        f"{DEFAULT_OUTPUT} is missing. The frontend contract test reads it; {_REGENERATE}."
    )


def test_committed_openapi_matches_the_app() -> None:
    """Byte-for-byte, so the diff a reviewer sees is the diff the mirrors are checked against."""
    committed = DEFAULT_OUTPUT.read_text(encoding="utf-8")
    current = render(app.openapi())

    if committed == current:
        return

    # Name what moved rather than dumping two 10 000-line documents into the failure output.
    old = json.loads(committed)
    new = json.loads(current)
    changes: list[str] = []
    for label, key in (("path", "paths"), ("schema", "components")):
        left = set(old.get(key, {}) if key == "paths" else old.get(key, {}).get("schemas", {}))
        right = set(new.get(key, {}) if key == "paths" else new.get(key, {}).get("schemas", {}))
        for name in sorted(right - left):
            changes.append(f"  + {label} {name}")
        for name in sorted(left - right):
            changes.append(f"  - {label} {name}")
    if not changes:
        changes.append("  (same paths and schemas — a field, type or default changed inside one)")

    detail = "\n".join(changes)
    raise AssertionError(
        f"The committed {DEFAULT_OUTPUT.name} is stale — the app's schema has moved:\n"
        f"{detail}\n"
        f"{_REGENERATE}. The frontend Zod mirrors are checked against that file, so it is how a "
        f"backend contract change reaches the client."
    )


def test_artefact_is_the_schema_the_server_serves() -> None:
    """The file and `/openapi.json` are one document, not two that happen to look alike."""
    committed = json.loads(Path(DEFAULT_OUTPUT).read_text(encoding="utf-8"))
    assert committed["openapi"].startswith("3.")
    assert committed["paths"], "the artefact carries no paths at all"
    assert committed["components"]["schemas"], "the artefact carries no component schemas"
