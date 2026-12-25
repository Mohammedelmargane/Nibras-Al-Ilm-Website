# SETUP — clean-machine install

Nibras Al-Ilm runs natively, **no Docker** (SPEC §1). This is a from-zero install on a
clean Linux/macOS machine. Windows users should use WSL2.
## 0. Moving from another machine

Everything versioned lives in the GitHub repo, so `git clone` plus the steps below rebuilds a
working machine. Four things are deliberately gitignored and do **not** come with the clone:

| Path | What it is | If you no longer have it |
| --- | --- | --- |
| `backend/.env` | Local secrets and DB/Redis URLs | Rebuild from `.env.example` (§3) |
| `backend/storage/fonts/` | Font binaries uploaded through admin | Re-upload each font in admin |
| `backend/storage/artwork/` | Artwork-library SVGs | Re-upload each item in admin |
| `backups/*.dump` | Local Postgres dumps | Regenerate with `make seed` |

Only the first is hard to reconstruct. Carry all four over as one archive, made on the **old**
machine from the repo root:

```bash
tar -czf ~/nibras-unversioned-$(date +%Y%m%d).tar.gz \
  backend/.env backend/storage/fonts backend/storage/artwork \
  backend/storage/products backend/storage/assets backups \
  .claude/settings.local.json
```

Copy that archive to external media or cloud storage. **Never commit or push it:** it holds live
credentials, and on a production host the sibling `storage/receipts/` and `storage/designs/` trees
hold customer data. Unpack it on the new machine after cloning:

```bash
cd Nibras-Al-Ilm-Website
tar -xzf /path/to/nibras-unversioned-YYYYMMDD.tar.gz
```

Then continue from §1. Do not copy `node_modules/`, `.venv/`, `.next/` or `backend/var/` between
machines — `make install` rebuilds them, and `backend/var/` is a disposable font cache that is
re-fetched from storage and re-verified on every read.

## 1. Prerequisites

Install these with your OS package manager:

| Tool | Version | Check |
|---|---|---|
| Python | 3.12+ | `python3 --version` |
| Node.js | 20+ | `node -v` |
| PostgreSQL | 16+ | `psql --version` |
| Redis | 7+ | `redis-cli --version` |
| GNU Make | any | `make --version` |

Ensure the PostgreSQL client build headers are present so the async driver installs
(`libpq-dev` on Debian/Ubuntu, bundled with the `postgresql` formula on macOS).

Two more sets of system libraries are needed, both of them by `make install`:

- **Cairo**, for the backend's `cairosvg` — the production renderer writes its true-size vector
  PDFs through it (SPEC §6).
- **Cairo + Pango + the image libraries**, for the frontend's `canvas` dev dependency, which is how
  the layout tests drive the real pinned Fabric in Node (CONVENTIONS §3).

On Debian/Ubuntu that is one line, and it covers both:

```bash
sudo apt-get install -y build-essential pkg-config \
  libcairo2-dev libpango1.0-dev libjpeg-dev libgif-dev librsvg2-dev
```

On macOS: `brew install cairo pango jpeg giflib librsvg pkg-config`.

**A Chromium for the browser tests.** `make test-e2e` runs the SPEC §14 Playwright specs, which need
a browser Playwright manages itself — not the Chrome you already have. `make install-web` brings in
`@playwright/test`; download the matching browser once, after that:

```bash
cd frontend && npx playwright install --with-deps chromium
```

It lands in `~/.cache/ms-playwright`, not in `node_modules`, so it survives a `make clean` and is
shared by every checkout on the machine. `--with-deps` installs the shared libraries headless
Chromium needs and will ask for sudo; drop it if you already have them. Skip this only if you never
run `make test-e2e` — nothing else in the project uses a browser.

**ClamAV, if you want to exercise the full order flow locally.** SPEC §9 requires a virus scan
before an uploaded file reaches staff, and the gate **fails closed**: with no scanner, every asset
stays `virus_scan_status = pending` and an order carrying a customer image cannot generate
production files or advance to `in_production`. The test suite does not need it (it drives a fake
clamd over a unix socket), and neither does anything text-only — but a local walkthrough of an
order with a placed image does:

```bash
sudo apt-get install -y clamav clamav-daemon    # then set VIRUS_SCAN_ENABLED=true in backend/.env
```

Full install, `StreamMaxLength`, and the systemd wiring are in `deploy/clamav.md`. Production is
**required** to run it.

## 2. Create the database and role

Postgres role `nibras` and database `nibras_dev` (matches `DATABASE_URL` in `backend/.env.example`):

```bash
# CREATEDB lets `make scratch-reset` drop and recreate nibras_scratch as this role.
sudo -u postgres psql -c "CREATE ROLE nibras LOGIN CREATEDB PASSWORD 'nibras';"
sudo -u postgres psql -c "CREATE DATABASE nibras_dev OWNER nibras;"
# Separate throwaway database for the test suite (rolled back after every test):
sudo -u postgres psql -c "CREATE DATABASE nibras_test OWNER nibras;"
# Throwaway database for live acceptance walkthroughs (data-mutating manual checks run
# here, never against nibras_dev). Reset any time with `make scratch-reset`:
sudo -u postgres psql -c "CREATE DATABASE nibras_scratch OWNER nibras;"
```

The three databases have distinct jobs: **`nibras_dev`** is your working data, **`nibras_test`**
is owned by the test suite (created/migrated/rolled back automatically), and **`nibras_scratch`**
is a disposable target for acceptance walkthroughs — anything that writes data over HTTP during a
manual check (see CONVENTIONS §3) runs against the scratch API (`make dev-api-scratch`) so a
demo never leaves cruft in `nibras_dev`.

Make sure Redis is running (`redis-cli ping` returns `PONG`). The test suite fakes Redis,
so it is not needed for `make test`.

## 3. Configure environment

The backend `.env` lives in `backend/`:

```bash
cp backend/.env.example backend/.env
```

Edit `backend/.env`: set a real `SECRET_KEY`
(`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`) and adjust
`DATABASE_URL` / `TEST_DATABASE_URL` / `REDIS_URL` if your local credentials differ.
`TEST_DATABASE_URL` must point at `nibras_test` for `make test` to run the DB tests
(they fail with a clear message if it is unset). Every key is documented inline in
`backend/.env.example`.

The frontend reads its own env from `frontend/` (Next.js convention):

```bash
cp frontend/.env.example frontend/.env.local
```

This step is **optional for a default local setup** — `NEXT_PUBLIC_API_BASE_URL` and the
`NEXT_PUBLIC_CURRENCY_*` values fall back to the local-dev defaults (API on
`http://localhost:8000`, LYD with a 1000 scale). Copy and edit it only when the API runs on a
different host/port or the currency differs; the values must match the backend's `CURRENCY_*`
(a dev-only check logs a loud error if they drift). Every key is documented inline in
`frontend/.env.example`.

## 4. Install dependencies

```bash
make install
```

This creates the backend virtualenv at `backend/.venv` and installs the Python
dependencies at the versions pinned in `backend/requirements.lock`, then runs `npm install` in
`frontend/`. The lock file's header says how to refresh it.

## 5. Database migrations and seed data

```bash
make migrate   # apply Alembic migrations   (available from Phase 1 / T3)
make seed      # load the demo catalogue     (available from Phase 1 / T7)
```

## 6. Run the app

In two terminals:

```bash
make dev-api   # FastAPI on http://127.0.0.1:8000  (available from T2)
make dev-web   # Next.js  on http://localhost:3000  (available from T8)
```

The API's OpenAPI schema is served at `http://127.0.0.1:8000/openapi.json`, with interactive
docs at `/docs`.

For a data-mutating acceptance walkthrough (creating/updating through the admin UI or API),
point the API at the throwaway scratch database instead — reset it, then run the scratch API in
place of `make dev-api` (CONVENTIONS §3):

```bash
make scratch-reset     # drop + recreate + migrate + seed nibras_scratch
make dev-api-scratch   # same host/port as dev-api — stop dev-api first
```

## 7. Quality checks

```bash
make lint      # ruff (backend) + eslint and tsc --noEmit (frontend)
make test      # pytest (backend, incl. the DB tests) + vitest (frontend pure modules)
make build     # next build + the SPEC §14 /configure bundle budget
make test-e2e  # the §14 Playwright browser specs — deliberately not part of `make test`
```

`make test` is the fast, hermetic gate: no browser, no server, nothing to set up beyond the test
database, so a hook can run it on every edit. `make test-e2e` is the opposite kind of check — it
drives a real browser through the checkout and configurator happy paths, so it needs the whole
system up. It builds that system itself rather than trusting what you have open:

1. `make build-web` — a **fresh** production build. `NEXT_PUBLIC_API_BASE_URL` and every component
   are inlined at build time, so a run against a stale `.next` would be grading yesterday's code.
2. `make scratch-reset` — a clean, seeded `nibras_scratch`. These specs place real orders, and
   CONVENTIONS §3 keeps data-mutating runs off `nibras_dev`.
3. It then starts the API against that database itself, and stops it again on the way out.

So **stop `make dev-api` first**: the target refuses to run while anything holds port 8000, because
both API targets bind the same port and it cannot tell which database is behind one it did not
start itself. Postgres and Redis must be running; a worker is not needed — these paths place an
order, they never render a production artefact.

A failing run leaves a screenshot and a trace under `frontend/test-results/`; open one with
`cd frontend && npx playwright show-trace test-results/<dir>/trace.zip`.

## 8. Deploying to a server

Everything above is a development machine. Production is a **single VPS, no containers** (SPEC §1):
uvicorn and `next start` on loopback ports, both reverse-proxied by Caddy, with the API, the web
process, the RQ worker and three timers all as systemd units. The artefacts are in `deploy/` and
`backend/scripts/`:

| File | What it is |
|---|---|
| `deploy/nibras-api.service` | uvicorn, `app.main:app` |
| `deploy/nibras-web.service` | `next start` — serves an existing build, does not make one |
| `deploy/nibras-worker.service` | the RQ consumer (renders + notifications) |
| `deploy/nibras-{asset-sweep,proof-reminder,backup}.timer` | the three scheduled jobs |
| `deploy/Caddyfile` | two vhosts, automatic HTTPS, and §13.6's optional `media.` host |
| `backend/scripts/backup_db.sh` | `pg_dump` + rotation + a **verified restore** (`--check`) |
| `bruno/` | the §16 API collection, generated from `openapi.json` |

**The full install, release and operations procedure is `docs/RUNBOOK.md` → "Production
operations".** Three things from it are worth knowing before you start, because each one fails
quietly rather than loudly:

1. **The API host and the site must share a registrable domain** (`nibras.ly` +
   `api.nibras.ly`). The session cookie is `SameSite=Lax`, judged on the registrable domain, so an
   unrelated API domain means authenticated requests silently stop carrying the session.
2. **`make build` before restarting `nibras-web`, every release.** `next build` inlines every
   `NEXT_PUBLIC_*` value and every component; restart without it and the site serves the previous
   release with no error anywhere.
3. **Caddy must proxy `/media/*` to the API, never serve it from disk.** The signature gate on
   §13.5's uploaded assets and on bank-transfer receipts lives *in the application*. The shipped
   Caddyfile does this correctly and says why in a comment.

## Make targets

Run `make help` for the full list: `install`, `dev-api`, `dev-web`, `migrate`, `seed`,
`build`, `test`, `test-e2e`, `lint`, `format`, `clean` (plus `dev-api-scratch` /
`scratch-reset` for acceptance walkthroughs, `openapi` / `contract` for the API contract
artefacts, and `backup` for the database dump + restore check).

> **Phase note:** Phases 1–5 are complete — every target above is functional, and each phase's
> SPEC §15 acceptance walkthrough has been run live and passes. Phase 5's was run on a phone-sized
> touch viewport end to end: a stole designed with clip art and rotated Arabic text, ordered,
> proof-approved and manufactured into per-colour cut files. See `docs/BUILD_STATE.md` for what is
> built, what is deferred, and what still needs real hardware (the Safari/iOS shaping gate and the
> sublimation colour calibration).
