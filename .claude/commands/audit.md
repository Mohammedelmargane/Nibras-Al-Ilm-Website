---
description: Read-only compliance audit against the spec
---

Use the spec-auditor agent. Read-only — do not modify any files.

Audit the codebase against docs/SPEC.md for:
- hardcoded colour names, method names or prices (Hard Rule 4)
- prices computed or trusted from the client (Hard Rule 2)
- design payloads accepted without server-side re-validation (Hard Rule 3)
- directional Tailwind classes (Hard Rule 5)
- user-facing strings not in message files
- money stored or computed as float
- requirements in completed phases that are not actually implemented

Report as a table: file:line, issue, spec section violated, severity.
Recommend fixes. Do not apply them.