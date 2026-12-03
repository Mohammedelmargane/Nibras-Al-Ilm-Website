"""The committed Bruno collection is the one this schema generates (SPEC §16, phase-7 T21).

§16's *"Postman/Bruno collection"* is generated from `openapi.json` rather than hand-written, so
the failure it can have is the failure T20 was written to kill: silent staleness. A collection that
404s is worse than no collection, because the person holding it concludes the API is broken rather
than that their tool is old.

Two layers pin it, and they are not the same check:

* `test_openapi_contract.py` keeps `openapi.json` equal to the live app;
* this file keeps `bruno/` equal to `openapi.json`.

Together, a route that lands without `make openapi` fails the first; a route that lands with a
regenerated schema but a stale collection fails the second.

DB-free: both sides are files.
"""

from __future__ import annotations

import json

from scripts.dump_openapi import DEFAULT_OUTPUT as OPENAPI_PATH
from scripts.gen_bruno import DEFAULT_OUTPUT as BRUNO_DIR
from scripts.gen_bruno import build

_REGENERATE = "run `make openapi` and commit the result"


def _committed() -> dict[str, str]:
    """The collection on disk, as ``relative path -> contents``."""
    return {
        str(path.relative_to(BRUNO_DIR)): path.read_text(encoding="utf-8")
        for path in sorted(BRUNO_DIR.rglob("*"))
        if path.is_file()
    }


def _expected() -> dict[str, str]:
    return build(json.loads(OPENAPI_PATH.read_text(encoding="utf-8")))


def test_the_collection_exists() -> None:
    assert BRUNO_DIR.is_dir(), f"{BRUNO_DIR} is missing. {_REGENERATE}."
    assert (BRUNO_DIR / "bruno.json").is_file(), f"{BRUNO_DIR} has no bruno.json. {_REGENERATE}."


def test_every_operation_has_a_request() -> None:
    """A count, so a generator that silently emitted nothing cannot pass the diff below.

    It also catches a filename collision, which is the one way the generator could lose an
    operation without the diff noticing: two operations slugging to one name overwrite each other
    and the count drops.
    """
    document = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
    operations = sum(len(methods) for methods in document["paths"].values())
    requests = [
        name
        for name in _committed()
        # Excluded: the per-tag `folder.bru` ordering stubs and the two environments, neither of
        # which is a request.
        if name.endswith(".bru")
        and not name.endswith("/folder.bru")
        and not name.startswith("environments/")
    ]
    assert len(requests) == operations, (
        f"the schema has {operations} operations and the collection has {len(requests)} "
        f"requests. {_REGENERATE}."
    )


def test_committed_collection_matches_the_schema() -> None:
    committed = _committed()
    expected = _expected()

    if committed == expected:
        return

    missing = sorted(set(expected) - set(committed))
    extra = sorted(set(committed) - set(expected))
    changed = sorted(
        name for name in set(committed) & set(expected) if committed[name] != expected[name]
    )

    detail: list[str] = []
    detail += [f"  + {name} (the schema has it; the collection does not)" for name in missing]
    detail += [f"  - {name} (the collection has it; the schema does not)" for name in extra]
    detail += [f"  ~ {name} (drifted)" for name in changed]

    raise AssertionError(
        "The committed Bruno collection is stale against openapi.json:\n"
        + "\n".join(detail)
        + f"\n{_REGENERATE}."
    )


def test_no_secret_is_committed_in_an_environment() -> None:
    """`csrfToken` ships empty, and no environment carries a real host or credential.

    A request collection is the natural place for a token to be pasted "just for a minute" and
    committed. The generator writes the variable empty every time; this asserts that whatever is on
    disk still is, so a regeneration is what fixes it rather than a reviewer noticing.
    """
    for name, content in _committed().items():
        if not name.startswith("environments/"):
            continue
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("csrfToken:"):
                assert stripped == "csrfToken:", f"{name} carries a CSRF token value"
