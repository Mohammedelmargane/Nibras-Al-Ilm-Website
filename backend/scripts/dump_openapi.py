"""Write the FastAPI OpenAPI schema to a file (SPEC §16, phase-7 T20).

`/openapi.json` has been exposed since Phase 1, but only over HTTP from a running server. Two
things need it as a **file**:

* the T20 contract check — `frontend/lib/api/contract.test.ts` compares every Zod mirror in
  `frontend/lib/api/*.ts` against this document, and a frontend suite that had to start a Python
  server to run would not be run;
* §16's Bruno collection, which is generated from the same document.

The artefact is **committed** (repo-root ``openapi.json``) rather than generated at test time, for
one reason worth more than the extra step: a change to a Pydantic response model then shows up as a
diff in a reviewed file. `tests/test_openapi_contract.py` fails when it goes stale and names this
script in the message.

Importing ``app.main`` builds the whole router tree but touches no database, no Redis and no
storage, so this runs from a clean checkout with only the backend venv installed.

Usage::

    python scripts/dump_openapi.py              # writes ../openapi.json
    python scripts/dump_openapi.py --output -   # writes to stdout
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = _REPO_ROOT / "openapi.json"


def render(schema: dict[str, Any]) -> str:
    """Serialise the schema exactly as the committed artefact stores it.

    ``ensure_ascii=False`` keeps the Arabic in route descriptions readable in a diff, and the
    trailing newline keeps the file POSIX-clean. Key order is left as FastAPI emits it —
    declaration order is what a reviewer wants to read, and it is deterministic for a given tree.
    """
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=False) + "\n"


def build() -> dict[str, Any]:
    """The live schema for the mounted app."""
    from app.main import app

    return app.openapi()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help='destination path, or "-" for stdout (default: repo-root openapi.json)',
    )
    args = parser.parse_args(argv)

    text = render(build())

    if args.output == "-":
        sys.stdout.write(text)
        return 0

    destination = Path(args.output)
    destination.write_text(text, encoding="utf-8")
    print(f"wrote {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
