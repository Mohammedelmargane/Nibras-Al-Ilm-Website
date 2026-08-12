# Nibras Al-Ilm — Day One Runbook

From an empty GitHub repo to your first completed task. Follow in order. Don't skip Step 7.

---

## Step 0 — Install the toolchain

You need these before anything else. Check what you already have:

```bash
node --version      # want 20.x LTS or newer
python3 --version   # want 3.12+
psql --version      # want 16.x
redis-cli --version # want 7.x
git --version
```

**On Windows:** install and work inside **WSL2 (Ubuntu)**, not native Windows. Redis has no supported native Windows build, and you'd be fighting path and line-ending problems for the whole project. VS Code connects to WSL seamlessly via the WSL extension, and Claude Code runs inside it. This is a one-hour setup that saves you weeks.

**Install on Ubuntu/WSL2:**
```bash
sudo apt update
sudo apt install -y postgresql postgresql-contrib redis-server python3.12-venv build-essential
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
sudo service postgresql start
sudo service redis-server start
```

**On macOS:**
```bash
brew install node@20 python@3.12 postgresql@16 redis
brew services start postgresql@16
brew services start redis
```

**Create the database and a project role:**
```bash
sudo -u postgres psql -c "CREATE USER nibras WITH PASSWORD 'devpassword' CREATEDB;"
sudo -u postgres psql -c "CREATE DATABASE nibras_dev OWNER nibras;"
psql -U nibras -d nibras_dev -h localhost -c "SELECT version();"   # must succeed
```

Do not move on until that last command prints a version string.

---

## Step 1 — Clone and open

```bash
cd ~/projects            # or wherever you keep code
git clone https://github.com/<your-username>/<your-repo>.git nibras
cd nibras
```

Open the folder in VS Code. If you're on WSL, open it via **Remote-WSL** so the terminal, the extension and the filesystem all live on the Linux side.

---

## Step 2 — Base files

Create `.gitignore`:

```gitignore
# Python
.venv/
__pycache__/
*.pyc
.pytest_cache/

# Node
node_modules/
.next/
out/

# Env & secrets
.env
.env.local
*.pem

# Storage & build artefacts
uploads/
storage/
production_files/

# OS / editor
.DS_Store
.idea/

# Claude Code local overrides
.claude/settings.local.json
```

Create the docs folder and move the specs in:

```bash
mkdir -p docs/phases
# copy your three markdown files into docs/, renaming the spec:
#   Nibras_Al_Ilm_Spec_v2.md        -> docs/SPEC.md
#   Nibras_Claude_Code_Setup.md     -> docs/CLAUDE_CODE_SETUP.md
#   this file                       -> docs/RUNBOOK.md
```

Create `docs/BUILD_STATE.md`:

```markdown
# BUILD_STATE

## Current position
Phase: 0 — setup
Last completed task: none
Next task: environment scaffolding

## Completed tasks
(none yet)

## Decisions made
- No Docker. Native dev setup; systemd + Caddy in production.
- Database: PostgreSQL 16 local, database `nibras_dev`, role `nibras`.

## Known gaps / deferred
(none yet)

## Deviations from spec
(none yet)
```

Commit:
```bash
git add .
git commit -m "chore: project docs and gitignore"
git push origin main
```

---

## Step 3 — Start Claude Code

In VS Code, open the Claude Code panel (or run `claude` in the integrated terminal from the repo root). Confirm it's pointed at the repo — ask it something trivial like `what files are in docs/?` and check the answer is real.

---

## Step 4 — Let it build its own scaffolding

Rather than hand-creating `.claude/` yourself, paste this:

```
Read docs/CLAUDE_CODE_SETUP.md in full.

Create exactly the files it specifies, with the contents given in that document:
- CLAUDE.md at the repo root (section 2)
- .claude/commands/task.md, phase.md, audit.md (section 3)
- .claude/agents/spec-auditor.md (section 4)
- .claude/hooks/check-hard-rules.sh (section 5), and chmod +x it
- .claude/settings.json (section 5)

Do not improvise or "improve" the contents — use what the document specifies.
Do not create any application code, folders, or placeholder files.
When done, list what you created and stop.
```

Review each file it wrote. Then verify the hook actually blocks something — this matters, an unverified hook is worse than no hook because you'll trust it:

```bash
echo '{"tool_input":{"file_path":"web/test.tsx","content":"<div className=\"ml-4\">x</div>"}}' \
  | .claude/hooks/check-hard-rules.sh; echo "exit=$?"
```

You want `exit=2` and the BLOCKED message. If you get `exit=0`, the hook isn't working — fix it before you write a single component.

Restart Claude Code so it picks up `settings.json` and `CLAUDE.md`, then check it loaded:

```
What are the six Hard Rules for this project?
```

It should answer from `CLAUDE.md` without reading any file. If it doesn't, the file isn't being picked up — check it's at the repo root and you opened the folder, not a parent directory.

```bash
git add . && git commit -m "chore: claude code configuration" && git push
```

---

## Step 5 — Set permissions

Run `/permissions` and confirm the allow/deny lists from `settings.json` are active. Verify `git push` is denied — try asking Claude to push and confirm it refuses or asks. You want to be the only one who pushes.

---

## Step 6 — Branch strategy

```bash
git checkout -b spike/arabic-canvas
```

Work happens on branches. `main` only receives merged, audited phases.

---

## Step 7 — The Arabic spike (do this before Phase 1)

**This is the step people skip and regret.** You are about to build a canvas-based design tool for an Arabic-speaking market. HTML canvas does not shape Arabic correctly by default — letters render disconnected and in visual rather than logical order. If Fabric.js can't be made to handle this acceptably, your entire frontend architecture changes. Find out now, not in month three.

Prompt:

```
This is a throwaway spike. Do not follow the phase plan and do not create project
structure — build a single standalone HTML file at spike/arabic-canvas.html.

Goal: determine whether Fabric.js v6 can render Arabic text correctly on canvas.

The file should render, on a Fabric canvas, using a real Arabic webfont
(Cairo or Noto Kufi Arabic):
  نبراس العلم
  دفعة ٢٠٢٦
  خريج كلية الهندسة المعلوماتية
  لا إله إلا الله

Test these specifically:
- letter joining (initial/medial/final forms)
- the lam-alef ligature in "لا"
- right-to-left ordering of words
- mixed Arabic and Latin in one string
- text on a curved path (arc), which the stole designs will need

Then write spike/FINDINGS.md: what rendered correctly, what didn't, with a verdict on
whether plain fabric.Textbox with direction rtl is sufficient, or whether we need
harfbuzzjs pre-shaping with glyphs rendered as paths.
```

Open the HTML in a browser and **look at it yourself**. Compare against the same strings rendered in normal HTML next to the canvas. Don't accept a written verdict you haven't visually confirmed.

Then record the outcome:

```
Append the spike verdict to docs/BUILD_STATE.md under "Decisions made", including
which text-rendering approach we will use in the configurator and why.
```

Commit the spike, merge it to main (it's documentation, not code you'll ship), and delete the branch.

---

## Step 8 — Plan Phase 1

```bash
git checkout main && git checkout -b phase-1-foundation
```

In Claude Code:
```
/clear
/phase 1
```

It will write `docs/phases/phase-1.md` and come back with questions — things like which auth approach, API response envelope shape, migration naming, folder structure.

**Answer every question, then have the answers written into `BUILD_STATE.md` under "Decisions made" before any code is written.** A decision that lives only in a chat message is gone the moment you `/clear`.

```
Here are my answers: [...]
Record these in docs/BUILD_STATE.md under "Decisions made", then write
docs/CONVENTIONS.md from the conventions we just agreed.
```

Review `docs/phases/phase-1.md`. If any task looks like it'll be more than ~400 lines of code, ask for it to be split. Commit both files.

---

## Step 9 — First real task

```
/clear
/task 1.1
```

Then, for every task, without exception:

1. **Read the plan before approving it.** Plan mode exists so you can catch a wrong approach at the cheapest possible moment.
2. **Run the verification commands yourself.** A task is done when it runs, not when the code looks right.
3. **`git diff` and actually read it.**
4. **Commit** — Claude does this as part of `/task`, but check the message is accurate.
5. **`/clear` before the next task.**

---

## Step 10 — The steady-state loop

```
Per task:      /clear → /task N.M → review plan → verify → git diff → commit
Per phase:     /clear → /phase N → answer questions → record in BUILD_STATE
End of phase:  /audit → fix findings → read full diff → merge to main → tag
```

Tag each completed phase: `git tag phase-1-complete && git push --tags`. Gives you a clean rollback point when something in Phase 4 turns out to have been broken since Phase 2.

---

## Checkpoints — you are on track if

| After | You have |
|---|---|
| Step 0 | `psql` connects to `nibras_dev`, `redis-cli ping` returns PONG |
| Step 4 | The hook test prints `exit=2`, and Claude recites the Hard Rules from memory |
| Step 7 | A browser screenshot of correctly-joined Arabic on canvas, and a recorded verdict |
| Step 8 | `docs/phases/phase-1.md` and `docs/CONVENTIONS.md` committed, decisions recorded |
| Step 9 | A running FastAPI app and a green `make test`, committed on `phase-1-foundation` |

---

## Things that will go wrong, and what to do

**Claude ignores a rule it followed yesterday.** Your context is long. `/clear` and restart the task. If the same rule slips twice, it belongs in a hook, not a prompt.

**A response gets truncated mid-file.** Don't say "continue" — you'll get a fragment and splice it wrong. Say: *"Split this task into two smaller tasks and give me the first one complete."*

**It starts task 1.4 while you asked for 1.3.** Stop it, `/clear`, and add the violated instruction to `CLAUDE.md`'s working agreement in stronger terms.

**Migrations drift from the models.** Add a Postgres MCP server (`/mcp`) so it reads the real schema rather than inferring it from migration files.

**You're four tasks deep and unsure the earlier ones still hold.** `/audit`. Do it before you build further, not after.
