"""Generate the §16 Bruno collection from the committed OpenAPI schema (phase-7 T21).

§16 asks for *"OpenAPI schema exposed and a Postman/Bruno collection"*. The schema half has been
exposed since Phase 1 and became a committed artefact at T20; this is the other half, **derived
from it** rather than hand-written, for the reason T20 exists: a hand-maintained copy of a contract
is a copy that drifts, and a request collection that 404s is worse than none because the person
holding it concludes the API is broken.

Run through ``make openapi``, which regenerates ``openapi.json`` and then this. Pinned by
``tests/test_bruno_collection.py``, which fails when the collection is behind the schema and names
that target.

**What a generated collection can and cannot give you.** Every route, verb, path parameter, query
parameter and request-body shape comes from the schema and is therefore always right. What it
cannot know is *order* and *state*: logging in before calling `/cart`, putting a real design id in
a path. Those live in the environment variables at the top of each request and in
``docs/RUNBOOK.md``. This is a complete, accurate index of the surface — not a scripted scenario.

**Layout.** One folder per OpenAPI tag, one ``.bru`` per operation, plus ``bruno.json`` and two
environments. Everything is emitted in sorted order with stable sequence numbers so the output is a
pure function of the schema — which is what lets the freshness test diff it.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCHEMA = _REPO_ROOT / "openapi.json"
DEFAULT_OUTPUT = _REPO_ROOT / "bruno"

COLLECTION_NAME = "Nibras Al-Ilm API"

# Methods that carry a body and, on this API, a CSRF token when the route is cookie-authorised
# (§13.7). OpenAPI does not describe the CSRF dependency, so the header is emitted on every
# state-changing request: it is required by the session-cookie routers and ignored by the
# capability-gated ones (`/orders/lookup`, `/proof/...`, the receipt upload), so one rule is
# correct everywhere and a per-route guess would not be.
_MUTATING = frozenset({"post", "put", "patch", "delete"})

# How deep to expand a request body before giving up and emitting an empty object. Four is past
# every nested shape this API accepts (a checkout's address, a personalisation row's values).
_MAX_BODY_DEPTH = 4


# --- Schema helpers -----------------------------------------------------------------------------


def _resolve(schema: dict[str, Any], document: dict[str, Any]) -> dict[str, Any]:
    """Follow a ``$ref`` into ``components.schemas``. Non-refs pass through."""
    ref = schema.get("$ref")
    if not ref:
        return schema
    name = ref.rsplit("/", 1)[-1]
    return document.get("components", {}).get("schemas", {}).get(name, {})


def _unwrap_nullable(schema: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Read Pydantic's ``anyOf: [T, null]`` as *nullable T*."""
    members = schema.get("anyOf")
    if not members:
        return schema, False
    rest = [m for m in members if m.get("type") != "null"]
    nullable = len(rest) < len(members)
    if len(rest) == 1:
        return rest[0], nullable
    return schema, nullable


def _placeholder(schema: dict[str, Any], document: dict[str, Any], depth: int) -> Any:
    """A template value of the right *shape* for one schema node.

    Not an example of valid data — the point is that a person opening the request sees the field
    names and types they have to fill in, with the enums spelled out, rather than an empty body
    they have to reconstruct from the docs.
    """
    schema, _ = _unwrap_nullable(schema)
    schema = _resolve(schema, document)

    if "default" in schema:
        return schema["default"]
    if "const" in schema:
        return schema["const"]
    if schema.get("enum"):
        return schema["enum"][0]

    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), None)

    if kind == "object" or "properties" in schema:
        if depth >= _MAX_BODY_DEPTH:
            return {}
        return _object_placeholder(schema, document, depth)
    if kind == "array":
        items = schema.get("items")
        if items is None or depth >= _MAX_BODY_DEPTH:
            return []
        return [_placeholder(items, document, depth + 1)]
    if kind == "integer":
        return 0
    if kind == "number":
        return 0
    if kind == "boolean":
        return False
    if kind == "string":
        fmt = schema.get("format")
        if fmt == "uuid":
            return "00000000-0000-0000-0000-000000000000"
        if fmt == "date-time":
            return "2026-01-01T00:00:00Z"
        if fmt == "date":
            return "2026-01-01"
        return ""
    # `Any` / an untyped dict column — a free-form object the caller fills in.
    return {}


def _object_placeholder(
    schema: dict[str, Any], document: dict[str, Any], depth: int
) -> dict[str, Any]:
    properties = schema.get("properties")
    if not properties:
        return {}
    return {name: _placeholder(child, document, depth + 1) for name, child in properties.items()}


# --- .bru rendering -----------------------------------------------------------------------------


def _block(name: str, lines: list[str]) -> str:
    if not lines:
        return ""
    body = "\n".join(f"  {line}" for line in lines)
    return f"{name} {{\n{body}\n}}\n"


def _bru_name(summary: str, method: str, path: str) -> str:
    """A human name for the request, and the basename of its file."""
    return summary.strip() or f"{method.upper()} {path}"


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "request"


def _bru_url(path: str) -> str:
    """`/orders/{order_number}` → `{{baseUrl}}/orders/:order_number` (Bruno's path-param form)."""
    return "{{baseUrl}}" + re.sub(r"\{([^}]+)\}", r":\1", path)


def _json_body(text: Any) -> str:
    """A JSON body block, indented to sit inside `body:json { … }` readably."""
    rendered = json.dumps(text, indent=2, ensure_ascii=False)
    return "\n".join(f"  {line}" for line in rendered.splitlines())


def render_request(
    *,
    method: str,
    path: str,
    operation: dict[str, Any],
    document: dict[str, Any],
    seq: int,
) -> str:
    name = _bru_name(operation.get("summary", ""), method, path)
    parameters = operation.get("parameters", [])
    request_body = operation.get("requestBody", {}).get("content", {})

    json_schema = request_body.get("application/json", {}).get("schema")
    multipart = request_body.get("multipart/form-data", {}).get("schema")
    urlencoded = request_body.get("application/x-www-form-urlencoded", {}).get("schema")

    if json_schema is not None:
        body_mode = "json"
    elif multipart is not None:
        body_mode = "multipartForm"
    elif urlencoded is not None:
        body_mode = "formUrlEncoded"
    else:
        body_mode = "none"

    parts: list[str] = [
        _block("meta", [f"name: {name}", "type: http", f"seq: {seq}"]),
        _block(
            method,
            [f"url: {_bru_url(path)}", f"body: {body_mode}", "auth: none"],
        ),
    ]

    path_params = [p for p in parameters if p.get("in") == "path"]
    if path_params:
        # `{{order_number}}` rather than an empty slot: a path parameter is almost always the same
        # value across several requests (one order number through the whole admin queue, one design
        # id through save/resume/quote), so binding it to an environment variable means filling it
        # in once instead of in every request. The variables are declared empty in both
        # environments — no slug, id or order number of the shop's own is committed (Rule 4).
        parts.append(
            _block("params:path", [f"{p['name']}: {{{{{p['name']}}}}}" for p in path_params])
        )

    query_params = [p for p in parameters if p.get("in") == "query"]
    if query_params:
        lines = []
        for parameter in query_params:
            value = _placeholder(parameter.get("schema", {}), document, 0)
            rendered = "" if value in ({}, [], None) else value
            # Optional parameters are emitted disabled, so a first send does not have to mean
            # "every filter at once" — Bruno's `~` prefix is an unchecked row.
            prefix = "" if parameter.get("required") else "~"
            lines.append(f"{prefix}{parameter['name']}: {rendered}")
        parts.append(_block("params:query", lines))

    headers: list[str] = []
    if body_mode == "json":
        headers.append("Content-Type: application/json")
    if method in _MUTATING:
        headers.append("X-CSRF-Token: {{csrfToken}}")
    if headers:
        parts.append(_block("headers", headers))

    if body_mode == "json":
        body = _placeholder(json_schema or {}, document, 0)
        parts.append("body:json {\n" + _json_body(body) + "\n}\n")
    elif body_mode in {"multipartForm", "formUrlEncoded"}:
        schema = _resolve(multipart or urlencoded or {}, document)
        lines = []
        for field, child in (schema.get("properties") or {}).items():
            resolved, _ = _unwrap_nullable(child)
            resolved = _resolve(resolved, document)
            # OpenAPI 3.1 says `contentMediaType`, where 3.0 said `format: binary`. FastAPI
            # emits the 3.1 spelling, so matching only on `format` would render every §5.7/§9
            # upload as an empty text field — a collection whose upload requests cannot upload.
            if resolved.get("format") == "binary" or resolved.get("contentMediaType"):
                lines.append(f"{field}: @file()")
            else:
                lines.append(f"{field}: ")
        block = "body:multipart-form" if body_mode == "multipartForm" else "body:form-urlencoded"
        parts.append(_block(block, lines))

    docs = [
        f"{operation.get('summary', '').strip() or name}",
        "",
        f"`{method.upper()} {path}` — operationId `{operation.get('operationId', '?')}`.",
        "",
    ]
    if path_params:
        # Which environment variables this request reads. Worth naming because one variable can
        # serve two different namespaces: `slug` is a *category* slug on
        # `/catalogue/categories/{slug}/products` and a *product* slug on
        # `/catalogue/products/{slug}`, so one value cannot satisfy both at once.
        docs += [
            "Path variables (set them in the environment): "
            + ", ".join(f"{{{{{p['name']}}}}}" for p in path_params),
            "",
        ]
    docs += [
        "Generated from openapi.json by backend/scripts/gen_bruno.py. Do not hand-edit: `make",
        "openapi` overwrites it, and tests/test_bruno_collection.py fails if it has drifted.",
    ]
    description = (operation.get("description") or "").strip()
    if description:
        docs = docs[:2] + description.splitlines() + [""] + docs[2:]
    parts.append(_block("docs", docs))

    return "\n".join(part for part in parts if part)


def render_folder_meta(tag: str, seq: int) -> str:
    return _block("meta", [f"name: {tag}", f"seq: {seq}"])


def render_collection_json() -> str:
    return (
        json.dumps(
            {
                "version": "1",
                "name": COLLECTION_NAME,
                "type": "collection",
                "ignore": ["node_modules", ".git"],
            },
            indent=2,
        )
        + "\n"
    )


def render_environment(base_url: str, path_variables: list[str]) -> str:
    """One environment: the host, the CSRF token, and a slot per path parameter.

    Every value but the host is **empty**, and that is the contract of a committed collection: no
    token, no order number, no customer's design id. `test_bruno_collection.py` asserts it stays
    that way, because an environment file is exactly where a real token gets pasted "just for a
    minute" and then committed.
    """
    lines = [f"baseUrl: {base_url}"]
    # Filled in from the `csrf_token` any auth response returns (§13.7).
    lines.append("csrfToken: ")
    lines += [f"{name}: " for name in path_variables]
    return _block("vars", lines)


# --- Generation ---------------------------------------------------------------------------------


def build(document: dict[str, Any]) -> dict[str, str]:
    """The whole collection as ``relative path -> file contents``. Pure, and order-stable."""
    files: dict[str, str] = {"bruno.json": render_collection_json()}

    by_tag: dict[str, list[tuple[str, str, dict[str, Any]]]] = {}
    path_variables: set[str] = set()
    for path in sorted(document.get("paths", {})):
        operations = document["paths"][path]
        for method in sorted(operations):
            operation = operations[method]
            tag = (operation.get("tags") or ["untagged"])[0]
            by_tag.setdefault(tag, []).append((method, path, operation))
            path_variables.update(
                parameter["name"]
                for parameter in operation.get("parameters", [])
                if parameter.get("in") == "path"
            )

    names = sorted(path_variables)
    files["environments/local.bru"] = render_environment("http://localhost:8000", names)
    # The production host is a placeholder on purpose — no real hostname is committed (Rule 4).
    files["environments/production.bru"] = render_environment("https://api.example.invalid", names)

    for folder_seq, tag in enumerate(sorted(by_tag), start=1):
        files[f"{tag}/folder.bru"] = render_folder_meta(tag, folder_seq)
        seen: set[str] = set()
        for seq, (method, path, operation) in enumerate(by_tag[tag], start=1):
            name = _bru_name(operation.get("summary", ""), method, path)
            base = _slug(f"{method}-{name}")
            # Two operations can share a summary (`Delete` on two resources); the verb is already
            # in the slug, so disambiguate with the path rather than a counter — a counter would
            # reshuffle every filename the day a route is added.
            if base in seen:
                base = _slug(f"{method}-{name}-{path}")
            seen.add(base)
            files[f"{tag}/{base}.bru"] = render_request(
                method=method,
                path=path,
                operation=operation,
                document=document,
                seq=seq,
            )

    return files


def write(files: dict[str, str], output: Path) -> None:
    """Replace ``output`` with exactly ``files`` — nothing stale survives a route being removed."""
    if output.exists():
        shutil.rmtree(output)
    for relative, content in sorted(files.items()):
        destination = output / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", default=str(DEFAULT_SCHEMA), help="path to openapi.json")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="collection directory")
    args = parser.parse_args(argv)

    document = json.loads(Path(args.schema).read_text(encoding="utf-8"))
    files = build(document)
    write(files, Path(args.output))
    print(f"wrote {len(files)} files to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
