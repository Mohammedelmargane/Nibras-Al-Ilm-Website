# Nibras Al-Ilm

Arabic-first e-commerce + web-to-print platform with a graduation stole configurator.

## Required reading
- Full requirements: `docs/SPEC.md`
- What is already built: `docs/BUILD_STATE.md`
- Code conventions: `docs/CONVENTIONS.md`

Read BUILD_STATE.md at the start of every session. Read the relevant SPEC.md
sections before writing code for a task.

## Hard Rules — never violate, never defer to a later phase
1. `canvas.toJSON()` is never a print file. Production artefacts are rendered
   server-side at physical dimensions (SPEC §6).
2. Prices are always recomputed server-side. Client prices are display hints only.
3. Client design payloads are always re-validated against the database before an
   order is accepted.
4. Rules come from database rows. No hardcoded colour names, method names or prices
   anywhere in the codebase.
5. Arabic/RTL is built in, never retrofitted. Tailwind logical properties only
   (`ms-`, `me-`, `ps-`, `pe-`, `start-`, `end-`). No `ml-`, `mr-`, `left-`,
   `right-`, `text-left`, `text-right`.
6. Fabric.js owns canvas geometry, Zustand owns configuration. One-way sync,
   canvas → store, debounced. Never set Fabric object properties from React state.

## Stack
Next.js App Router, TypeScript strict, Tailwind, Zustand, TanStack Query,
Fabric.js v6. FastAPI, SQLAlchemy 2.0 async, Pydantic v2, PostgreSQL, Alembic,
Redis, RQ. No Docker. Money as integers in minor units, never floats.
All user-facing strings in message files — no literals in components.

## Commands
- API dev: `make dev-api`
- Web dev: `make dev-web`
- Migrate: `make migrate`
- Tests: `make test`
- Lint: `make lint`

## Working agreement
- One task per session. Do not start the next task unprompted.
- Never scaffold placeholder files for future phases.
- If SPEC.md is silent or ambiguous on something you need, ask. Do not decide silently.
- If you think the spec is wrong, say so before implementing it.
- **A task that names both a backend surface and an admin/UI surface is not complete until both
  exist.** Shipping the router and stopping is partial delivery, not completion. Record it as
  **backend-complete / UI-deferred** with a pointer to the phase that closes it, and add the gap to
  "Known gaps / deferred" in the same commit. "A later task can add it" is not a pointer — it names
  no owner, and three entries closed that way sat unbuilt for five phases.
- After completing a task, append to docs/BUILD_STATE.md and commit.