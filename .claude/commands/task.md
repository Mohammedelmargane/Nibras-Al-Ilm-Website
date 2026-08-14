---
description: Implement a single numbered task from the current phase plan
---

Implement task $ARGUMENTS.

Before writing any code:
1. Read docs/BUILD_STATE.md and confirm the task's dependencies are complete.
2. Read the task definition in docs/phases/.
3. Read the SPEC.md sections that govern it.
4. State: the task, the governing spec sections, and which Hard Rules apply.

Then enter plan mode and propose the change before implementing.

After implementation:
- Run `make lint` and `make test`. Fix what fails.
- Give me the exact commands to verify this works and what correct output looks like.
  For a live walkthrough, state which server each step uses: any step that **mutates data
  over HTTP** (create/update/delete via the API) runs against the **scratch API**
  (`make dev-api-scratch`), never the dev API (CONVENTIONS §3); read-only steps may use
  either. Start from a clean state with `make scratch-reset` when a walkthrough writes data.
- Append the completed task to docs/BUILD_STATE.md.
- Commit with message: `feat(<scope>): <task name> [task $ARGUMENTS]`

Do not begin the next task.