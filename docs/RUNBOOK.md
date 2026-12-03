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

---

# Production operations

Everything above is the development loop. This half is the live VPS: how it is installed, how a
release goes out, what to read when something breaks, and how the backup is proved. The artefacts
it refers to are in `deploy/` and `backend/scripts/`; SPEC §1 "Deployment (no containers)" and §16
are what they satisfy.

## The shape of a host

One VPS, no containers. Five processes, all systemd:

| Unit | What it is | Notes |
|---|---|---|
| `nibras-api.service` | uvicorn, `app.main:app` | loopback only; Caddy is the only client |
| `nibras-web.service` | `next start` | loopback only; serves an existing build |
| `nibras-worker.service` | RQ consumer | production renders + notification dispatch |
| `nibras-asset-sweep.timer` | daily | §13.5 guest-upload retention |
| `nibras-proof-reminder.timer` | hourly | §8 unapproved-proof nudges |
| `nibras-backup.timer` | 02:30 nightly | `pg_dump` + rotation + a **verified restore** |

Plus Caddy, which terminates TLS for two hostnames and proxies both upstreams.

**A dead worker is this platform's one silent failure.** Notifications and production renders are
accepted, queued, and never run — the customer's order simply stops moving. `/health` has a
`queue` probe for exactly that (phase-7 D32); see "Reading /health" below.

## Install

```bash
# 1. User, layout, code
sudo useradd --system --home /opt/nibras --shell /usr/sbin/nologin nibras
sudo install -d -o nibras -g nibras /opt/nibras /var/backups/nibras
sudo -u nibras git clone <repo> /opt/nibras && cd /opt/nibras

# 2. Prerequisites: Postgres 16+, Redis 7+, Node 20+, Python 3.12+ (SETUP.md §1), then
sudo -u nibras make install

# 3. Config. Every key is documented inline in the two templates.
sudo -u nibras cp backend/.env.example backend/.env    # SECRET_KEY, DATABASE_URL, REDIS_URL,
                                                       # SESSION_COOKIE_SECURE=true, CORS, ...
sudo -u nibras cp frontend/.env.example frontend/.env.production
sudo chmod 600 backend/.env                            # it holds the DB password and SECRET_KEY

# 4. Schema and demo data
sudo -u nibras make migrate
sudo -u nibras make seed         # optional: only for a demo shop. The script now enforces this —
                                 # it refuses a database holding orders or designs (T30). To pick up
                                 # Setting keys a new release added without touching the shop's
                                 # values: make seed SEED_ARGS=--keep-settings

# 5. Build the frontend BEFORE starting its unit (see "Releasing" below)
sudo -u nibras make build

# 6. Units
sudo cp deploy/nibras-*.service deploy/nibras-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now nibras-api nibras-web nibras-worker
sudo systemctl enable --now nibras-asset-sweep.timer nibras-proof-reminder.timer nibras-backup.timer

# 7. Caddy. Both hostnames must already resolve here, or the ACME challenge fails.
sudo apt install caddy                                 # or the official Caddy apt repo
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile
sudo systemctl edit caddy    # add: [Service]
                             #      Environment=NIBRAS_WEB_HOST=nibras.ly
                             #      Environment=NIBRAS_API_HOST=api.nibras.ly
                             #      Environment=NIBRAS_ACME_EMAIL=ops@example.ly
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl restart caddy
```

**The API host and the site must share a registrable domain.** `nibras.ly` + `api.nibras.ly` is
fine; `nibras.ly` + `nibras-api.net` is not. The session cookie is `SameSite=Lax`, which is judged
on the registrable domain, so an unrelated API domain means every authenticated request silently
stops carrying the session — and CORS being configured correctly does not help, because CORS governs
whether the *response* may be read while SameSite governs whether the *cookie* is sent at all. The
symptom is a site that logs you in and then behaves as a guest. Full reasoning: D34, beside
`SESSION_COOKIE_SAMESITE` in `backend/.env.example`, and at the top of `deploy/Caddyfile`.

## Releasing

Order matters, and getting it wrong fails quietly rather than loudly.

```bash
cd /opt/nibras
sudo -u nibras git pull
sudo -u nibras make install      # if dependencies moved
sudo -u nibras make migrate      # additive; run before the new code serves
sudo -u nibras make build        # REQUIRED - see below
sudo systemctl restart nibras-api nibras-worker nibras-web
```

**`make build` is not optional and skipping it is invisible.** Every `NEXT_PUBLIC_*` value and
every component is inlined by `next build`; `next start` serves whatever is in `.next/`. Pull new
code, restart `nibras-web` without rebuilding, and the site serves the previous release with no
error in any log. The same applies to editing `frontend/.env.production`.

**Two keys in that file are the exception, and knowing which way round saves an argument.**
`SITE_URL` and `REVALIDATE_SECRET` are deliberately *not* `NEXT_PUBLIC_` — they are read at run
time, so changing either needs a restart and **not** a rebuild. Everything else in the file needs
the rebuild.

Restart the **worker** on every release too. It loads the render code at start, so a worker left on
the old code renders production files with the old geometry — the one defect class that reaches a
customer as a physical object.

## The storefront cache, and the SEO surfaces

The catalogue pages — `/`, `/<locale>/category/<slug>`, `/<locale>/product/<slug>` — are served
from Next's cache with a **one-hour** staleness backstop (§14 "statically cacheable"). They are not
rebuilt on every request, so an admin edit does not appear by itself.

**What closes that gap:** after every admin catalogue write the API posts the touched slugs to
`POST {PUBLIC_WEB_BASE_URL}/api/revalidate`, and the site drops those pages. Switch it on by
setting the *same* secret in two places:

| File | Key | Note |
|---|---|---|
| `backend/.env` | `WEB_REVALIDATE_SECRET` | restart `nibras-api` |
| `frontend/.env.production` | `REVALIDATE_SECRET` | restart `nibras-web` — **no rebuild** |

**Empty means off**, and off is the shipped default: nothing is sent, nothing errors, and the
catalogue is at most an hour behind. That is a legitimate way to run; it is just not the one anyone
expects after editing a price.

**When an edit does not show up**, read the API log for the one line that says so:

```bash
journalctl -u nibras-api | grep web.revalidate
```

- `web.revalidate.sent` — delivered. If the page is still old, give it one more reload: a dropped
  page is served stale once while it regenerates.
- `web.revalidate.failed` with `status_code: 401` — **the two secrets do not match.** This is the
  common one, and nothing else anywhere reports it.
- `web.revalidate.failed` with a connection error — `nibras-web` was down or restarting. The edit
  is saved; only the cache is stale. Re-save the product, or wait out the hour.
- *nothing at all* — the webhook is switched off (no `WEB_REVALIDATE_SECRET`), which is the
  default.

**To force a full refresh** without an admin edit, restart `nibras-web`: the cache does not survive
a restart.

`/sitemap.xml` and `/robots.txt` are generated from the live catalogue and need no maintenance —
but both are built from **`SITE_URL`**, so if that is wrong every canonical link, `hreflang` and
sitemap entry points at the wrong host and the site is effectively unindexable. Check it after any
domain change:

```bash
curl -s https://nibras.ly/robots.txt
curl -s https://nibras.ly/sitemap.xml | head -20
```

## Reading the logs

`SENTRY_DSN` ships empty (D31): the shop has no Sentry account, so **the structured JSON logs are
the error tracker**. They are not a fallback — they are the thing.

```bash
# Everything the API has said, as JSON objects, one per line
journalctl -u nibras-api -o cat | jq .

# Only failures, with their tracebacks
journalctl -u nibras-api -o cat | jq 'select(.event == "request.failed")'

# One customer's report: they quote the X-Request-ID the error page showed them
journalctl -u nibras-api -o cat | jq 'select(.request_id == "01J...")'

# Follow, compactly
journalctl -u nibras-api -o cat -f | jq -c '{ts: .timestamp, event, level, request_id}'

# The queue: what the worker actually ran
journalctl -u nibras-worker -o cat | jq 'select(.event | startswith("render"))'

# Last night's backup, and whether its restore check passed
journalctl -u nibras-backup.service --since yesterday
systemctl list-timers 'nibras-*'
```

Every response carries an `X-Request-ID`; `RequestContextMiddleware` binds it to every line written
while serving that request, and the frontend surfaces it on an error. That is the whole point of it
— "it broke this morning" becomes one `jq` filter instead of a search through a day's traffic.

**PII is redacted at the sink, by key** (`core.logging.is_sensitive_key`), and capability tokens are
redacted **by shape** wherever they appear in a string — a `/proof/<token>` or `/class/<token>` URL
is scrubbed out of a log line and out of a Sentry event by the same rule (D33). A phone number
inside an exception *message* is deliberately left alone; the boundary is a test. A new route with a
capability in its URL adds its path segment in the two places CONVENTIONS §3 names.

## Reading /health

```bash
curl -s https://api.nibras.ly/health | jq .
```

Each dependency reports `up`/`down` **and** whether it is critical:

- any **critical** dependency down (the database) -> `"unhealthy"`, HTTP **503**;
- only **non-critical** down (Redis, storage, the queue, the virus scanner) -> `"degraded"`,
  HTTP **200**;
- all up -> `"healthy"`, HTTP **200**.

`degraded` is not "fine". The queue being down means orders stop progressing while checkout keeps
accepting them. Alert on `degraded` as well as on `unhealthy`; the distinction is about whether to
take the site *off*, not about whether to wake someone.

Two probes are conditional, because a probe for a dependency the deployment does not have is worse
than no probe: `virus_scan` only when `VIRUS_SCAN_ENABLED`, `queue` only when `QUEUE_IS_ASYNC`.

## Backups, and proving one

`deploy/nibras-backup.timer` runs `backend/scripts/backup_db.sh --check` at 02:30. `--check`
restores the dump it has just written into a throwaway database, compares it table by table against
the source, asserts the restored `alembic_version`, and drops it. **That flag is the point of the
script** (D36): an unverified backup turns "we have no backups" — which someone would act on — into
"we have backups", which nobody checks until the night it matters.

```bash
# By hand, any time. Target: DATABASE_URL, else backend/.env. Output: BACKUP_DIR, else ./backups.
make backup
# or explicitly:
BACKUP_DIR=/var/backups/nibras backend/scripts/backup_db.sh --check
```

A real restore, onto a new host or over a broken database:

```bash
# 1. Take the site out of service first - an API writing to a database you are replacing is worse
#    than downtime.
sudo systemctl stop nibras-api nibras-web nibras-worker

# 2. Restore into a NEW database, never over the live one: if the dump is bad you still have the
#    original to compare against.
createdb nibras_restored
pg_restore --dbname=postgresql://.../nibras_restored --no-owner --no-privileges --exit-on-error \
  /var/backups/nibras/nibras-nibras-20260911T023000Z.dump

# 3. Check what you got before you trust it.
psql postgresql://.../nibras_restored -c 'SELECT version_num FROM alembic_version'
psql postgresql://.../nibras_restored -c 'SELECT count(*) FROM "order"'

# 4. Point DATABASE_URL at it, `make migrate` if the code is newer than the dump, and start up.
```

**Cron instead of the timer**, for a host that prefers it — §1's own wording. The timer buys
journal capture, a `Persistent=true` catch-up after downtime, and `systemctl list-timers`:

```cron
30 2 * * * cd /opt/nibras/backend && BACKUP_DIR=/var/backups/nibras scripts/backup_db.sh --check
```

## The API collection

`bruno/` is a [Bruno](https://usebruno.com) collection covering every route, **generated** from
`openapi.json` rather than hand-written (`make openapi`), and pinned by
`backend/tests/test_bruno_collection.py` so it cannot go stale behind the API (D37).

```bash
cd bruno && npx --yes @usebruno/cli run catalogue --env local
```

Open the folder in the Bruno app, pick the `local` or `production` environment, and fill in the
variables: `baseUrl`, `csrfToken` (from the `csrf_token` any auth response returns), and one per
path parameter. All of them ship **empty** — no token, hostname, order number or design id of the
shop's own is committed, and a test asserts it stays that way.

Two things a generated collection cannot know, so they are on you: **order** (log in before calling
`/cart`) and **which namespace a shared variable means** — `slug` is a *category* slug on
`/catalogue/categories/{slug}/products` and a *product* slug on `/catalogue/products/{slug}`, so one
value cannot satisfy both at once. Each request's `docs` block names the variables it reads.

## What is not automated

- **No monitoring or alerting.** `/health` is a probe; nothing polls it. Point whatever you already
  use at it and alert on `degraded` and `unhealthy` both.
- **No log shipping or retention policy.** The journal's defaults apply; set `SystemMaxUse=` in
  `journald.conf` deliberately rather than discovering it full.
- **No off-host backup copy.** `backup_db.sh` writes to local disk and rotates there. A dump on the
  same disk as the database survives a dropped table and not a dead host — copy
  `/var/backups/nibras` somewhere else on a schedule.
- **No storage backup.** The database dump does not contain `storage/` — customer uploads,
  production artefacts and proofs live on disk. Back that directory up too: the §6 artefacts
  can be re-rendered from a restored database, but a customer's uploaded artwork cannot.
