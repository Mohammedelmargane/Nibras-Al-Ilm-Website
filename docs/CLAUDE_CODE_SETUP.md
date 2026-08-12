# Nibras Al-Ilm — Building It in Claude Code

The spec doesn't change. What changes is that the rules stop being *requests* and start being *enforced* — some by files Claude reads every session, some by hooks that mechanically block a bad edit before it lands.

---

## 1. Repository layout

```
nibras/
├── CLAUDE.md                  ← read automatically every session. Keep it SHORT.
├── docs/
│   ├── SPEC.md                ← Nibras_Al_Ilm_Spec_v2.md, renamed
│   ├── BUILD_STATE.md         ← current phase, decisions, deviations
│   ├── CONVENTIONS.md         ← written in Phase 1, then frozen
│   └── phases/
│       ├── phase-1.md         ← task breakdown, generated before the phase starts
│       └── phase-2.md
├── .claude/
│   ├── settings.json          ← permissions + hooks
│   ├── commands/
│   │   ├── task.md            ← /task 1.3
│   │   ├── phase.md           ← /phase 2
│   │   └── audit.md           ← /audit
│   ├── agents/
│   │   └── spec-auditor.md    ← read-only compliance checker
│   └── hooks/
│       └── check-hard-rules.sh
├── api/                       ← FastAPI
└── web/                       ← Next.js
```

Put `SPEC.md` in the repo, not in your head. Claude reads it on demand instead of you re-pasting it.

---

## 2. CLAUDE.md — paste this

Keep it short deliberately. A long CLAUDE.md gets diluted; every line competes with every other line for attention. Anything context-specific goes into a command or the spec, not here.

```markdown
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
- After completing a task, append to docs/BUILD_STATE.md and commit.
```

Run `/init` first if you like — it generates a starter file from your repo — then replace it with the above.

---

## 3. Custom commands

### `.claude/commands/task.md`

```markdown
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
- Append the completed task to docs/BUILD_STATE.md.
- Commit with message: `feat(<scope>): <task name> [task $ARGUMENTS]`

Do not begin the next task.
```

### `.claude/commands/phase.md`

```markdown
---
description: Verify the previous phase and plan the next one. No code.
---

Do not write any implementation code in this session.

For phase $ARGUMENTS:
1. Verify the previous phase against its acceptance criteria in SPEC.md §15.
   List anything that does not actually pass, with file references.
2. List every Hard Rule this phase touches.
3. Break the phase into numbered tasks of roughly 200-400 lines each. For each:
   name, files touched, spec sections, dependencies, verification method.
4. List every ambiguity the spec leaves open for this phase, as direct questions
   with your recommended answer.

Write the result to docs/phases/phase-$ARGUMENTS.md.
```

### `.claude/commands/audit.md`

```markdown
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
```

Run `/audit` at the end of every phase. It is the cheapest bug-prevention you have.

---

## 4. The subagent

`.claude/agents/spec-auditor.md` — a separate context window, so a large audit doesn't fill up your working session:

```markdown
---
name: spec-auditor
description: Read-only auditor that checks the codebase against docs/SPEC.md
tools: Read, Grep, Glob
---

You audit code against docs/SPEC.md. You never modify files.

Report findings as a table: file:line, issue, spec section violated, severity
(critical / major / minor). Be specific — cite the exact line, not "somewhere in
the pricing module". If you find no issues in a category, say so explicitly rather
than omitting it.
```

Restricting `tools` to read-only means it structurally cannot "helpfully fix" something mid-audit.

---

## 5. Hooks — where the rules become mechanical

This is the part Projects can't do. A `PreToolUse` hook runs before a file write and can veto it outright.

`.claude/hooks/check-hard-rules.sh`:

```bash
#!/usr/bin/env bash
# Blocks writes that violate mechanically-checkable Hard Rules.
# Exit 2 = deny the tool call and tell Claude why.

input=$(cat)
path=$(echo "$input" | jq -r '.tool_input.file_path // empty')
content=$(echo "$input" | jq -r '.tool_input.content // .tool_input.new_string // empty')

[ -z "$content" ] && exit 0

# Hard Rule 5 — directional Tailwind classes
if [[ "$path" == *.tsx || "$path" == *.jsx || "$path" == *.css ]]; then
  if echo "$content" | grep -Eq '\b(class|className)="[^"]*\b(ml-|mr-|pl-|pr-|left-|right-|text-left|text-right)'; then
    echo "BLOCKED: directional Tailwind class detected. Hard Rule 5 requires logical properties (ms-, me-, ps-, pe-, start-, end-, text-start, text-end)." >&2
    exit 2
  fi
fi

# Money as float in the backend
if [[ "$path" == api/*.py ]]; then
  if echo "$content" | grep -Eq '(price|amount|total|subtotal|fee)[a-z_]*\s*:\s*float'; then
    echo "BLOCKED: money typed as float. Use integer minor units." >&2
    exit 2
  fi
fi

exit 0
```

Wire it in `.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          { "type": "command", "command": ".claude/hooks/check-hard-rules.sh" }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          { "type": "command", "command": "make lint-changed || true" }
        ]
      }
    ]
  },
  "permissions": {
    "allow": [
      "Bash(make *)",
      "Bash(npm run *)",
      "Bash(pytest *)",
      "Bash(alembic *)",
      "Bash(git add *)",
      "Bash(git commit *)",
      "Bash(git diff *)",
      "Bash(git status)"
    ],
    "deny": [
      "Bash(rm -rf *)",
      "Bash(git push *)",
      "Bash(psql * -c \"DROP*\")",
      "Read(./.env)",
      "Read(./**/*.pem)"
    ]
  }
}
```

`git push` in the deny list is deliberate. You want to review before anything leaves your machine.

Add a hook per rule as you discover which ones you keep having to re-explain. A rule you've stated twice belongs in a hook, not in a prompt.

---

## 6. The per-task loop

```
/clear                        # fresh context — do this between every task
/task 1.3                     # Claude reads BUILD_STATE, SPEC, plans, implements
                              # review the plan before approving
                              # run the verification commands yourself
git diff                      # actually read it
/clear
/task 1.4
```

**Between phases:**
```
/clear
/phase 2                      # verify phase 1, plan phase 2, no code
                              # answer its questions → they go into BUILD_STATE.md
/audit                        # compliance check before moving on
```

### Session hygiene

- `/clear` between tasks, always. Carrying a finished task's context into the next one is how Claude starts optimising for consistency with what it just wrote instead of with the spec.
- `/context` when a session feels long — it shows what's actually consuming the window.
- `/compact` only *between* tasks, never mid-task. Compaction summarises, and summaries lose exactly the specific detail you're relying on.
- Use plan mode (`/plan`) for anything touching the pricing engine, the production pipeline, or the configurator state sync. Read the plan properly before approving — that's the cheapest possible moment to catch a wrong approach.

---

## 7. Git discipline

- Branch per phase: `phase-1-foundation`, `phase-2-checkout`.
- Commit per task, with the task number in the message. Your git log becomes a second, tamper-proof BUILD_STATE.
- Never let Claude push. Review, then push yourself.
- Before merging a phase branch: run `/audit`, then read the full diff.

`BUILD_STATE.md` still earns its place even with git — git tells you *what changed*, BUILD_STATE tells you *what was decided and why*, which is the thing you'll actually forget.

---

## 8. Worth adding once you're moving

- **A Postgres MCP server**, so Claude can inspect your real schema rather than reasoning from the migration files. Removes a whole class of "the model doesn't match the database" bugs. `/mcp` to set it up.
- **Git worktrees** for parallel work — e.g. the frontend configurator in one, backend production pipeline in another, as separate sessions on separate branches. Only useful once phases stop being strictly sequential.
- **A `/verify` command** that runs the acceptance criteria for the current phase and reports pass/fail per criterion.

---

## 9. First three things to do

1. `git init`, drop `SPEC.md` and the starter `BUILD_STATE.md` into `docs/`, write `CLAUDE.md`, commit.
2. Run `/phase 1` and answer the questions it comes back with. Put every answer into `BUILD_STATE.md` before writing a line of code.
3. **Before task 1.1, spike the Arabic canvas text problem (SPEC §5.5) in a throwaway branch.** A day spent there now is worth more than anything else in this document — if Fabric can't shape Arabic acceptably, your entire frontend architecture changes, and you want to learn that before six phases are stacked on top of it.
