# Nibras Al-Ilm — developer commands (no Docker; native dev per SPEC §1).
# See SETUP.md for a clean-machine install.

BACKEND_DIR  := backend
FRONTEND_DIR := frontend
VENV         := $(BACKEND_DIR)/.venv
PY           := $(VENV)/bin/python
PIP          := $(VENV)/bin/pip
RUFF         := $(VENV)/bin/ruff

API_HOST ?= 127.0.0.1
API_PORT ?= 8000

# The page the §14 performance proxy measures: the configurator in its default locale.
LIGHTHOUSE_URL ?= http://localhost:3000/ar/configure

# The §13.4 quote budget `make loadcheck` gives its own API. Comfortably above the run's own
# volume (2 x --requests) and nothing like unlimited: a runaway refetch loop still exhausts it.
# LOADCHECK_ARGS passes the script's flags through — e.g. `make loadcheck LOADCHECK_ARGS="-h"`,
# or `LOADCHECK_ARGS="--concurrency 10 --requests 100"` for a quick pass on a busy machine.
LOADCHECK_QUOTE_LIMIT ?= 5000
LOADCHECK_ARGS        ?=

# Extra flags for `make seed`. The two that matter on a configured shop:
#   SEED_ARGS=--keep-settings    create Setting rows a new release added, keep the shop's values
#   SEED_ARGS=--over-real-data   seed anyway over orders/designs (resets prices, stock, password)
SEED_ARGS ?=

# Worker processes for `make loadcheck`'s API. Matches deploy/nibras-api.service's own
# `Environment=WEB_CONCURRENCY=2` fallback, so the load check measures the deployed shape.
WEB_CONCURRENCY ?= 2

# Throwaway database for live acceptance walkthroughs (see CONVENTIONS §3). Its name is fixed
# here (never taken from input) so the destructive scratch-reset can only ever hit this DB.
SCRATCH_DB_NAME ?= nibras_scratch

.DEFAULT_GOAL := help
.PHONY: help install install-api install-web dev-api dev-api-scratch dev-web migrate seed seed-shipping \
        dev-worker dev-worker-scratch \
        proof-reminders asset-sweep asset-sweep-scratch lighthouse-configure loadcheck \
        scratch-reset openapi contract backup \
        build build-web test test-api test-web test-fast test-e2e lint lint-api lint-web \
        lint-changed format clean

help: ## Show this help
	@echo "Nibras Al-Ilm — make targets:"
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
	  | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

## --- Setup -------------------------------------------------------------------

install: install-api install-web ## Install backend + frontend dependencies

# `requirements.lock` pins every version (pyproject.toml only sets lower bounds). Its header says how
# to refresh it.
install-api: ## Create the backend venv and install the locked Python deps
	python3 -m venv $(VENV)
	$(PIP) install --upgrade pip
	cd $(BACKEND_DIR) && .venv/bin/pip install -c requirements.lock -e ".[dev]"

install-web: ## Install frontend Node deps
	cd $(FRONTEND_DIR) && npm install

## --- Run ---------------------------------------------------------------------

dev-api: ## Run the FastAPI dev server (auto-reload)
	cd $(BACKEND_DIR) && .venv/bin/uvicorn app.main:app --reload --host $(API_HOST) --port $(API_PORT)

dev-api-scratch: ## Run the API bound to the throwaway scratch DB (use for data-mutating acceptance walkthroughs)
	@cd $(BACKEND_DIR) && \
	  base="$$(sed -n 's/^DATABASE_URL=//p' .env 2>/dev/null | head -n1)"; \
	  url="$${SCRATCH_DATABASE_URL:-$$(printf '%s' "$$base" | sed 's|/[^/]*$$|/$(SCRATCH_DB_NAME)|')}"; \
	  if [ -z "$$url" ]; then \
	    echo "make dev-api-scratch: no DATABASE_URL in backend/.env and no SCRATCH_DATABASE_URL set" >&2; exit 2; \
	  fi; \
	  echo "dev-api-scratch: binding API to $$url (same host/port as dev-api — stop dev-api first)"; \
	  DATABASE_URL="$$url" .venv/bin/uvicorn app.main:app --reload --host $(API_HOST) --port $(API_PORT)

dev-web: ## Run the Next.js dev server
	cd $(FRONTEND_DIR) && npm run dev

dev-worker: ## Run the RQ background worker against DATABASE_URL (notification dispatch + production renders)
	cd $(BACKEND_DIR) && .venv/bin/python -m app.worker

# The worker renders production files by loading the order from ITS OWN database connection, so a
# scratch walkthrough needs the worker on the same DB as the API — `make dev-worker` reads .env and
# would sit on nibras_dev while dev-api-scratch serves nibras_scratch, and every render job would
# fail to find the order. Same URL derivation as dev-api-scratch / scratch-reset.
dev-worker-scratch: ## Run the RQ worker bound to the scratch DB (pair with dev-api-scratch)
	@cd $(BACKEND_DIR) && \
	  base="$$(sed -n 's/^DATABASE_URL=//p' .env 2>/dev/null | head -n1)"; \
	  url="$${SCRATCH_DATABASE_URL:-$$(printf '%s' "$$base" | sed 's|/[^/]*$$|/$(SCRATCH_DB_NAME)|')}"; \
	  if [ -z "$$url" ]; then \
	    echo "make dev-worker-scratch: no DATABASE_URL in backend/.env and no SCRATCH_DATABASE_URL set" >&2; exit 2; \
	  fi; \
	  echo "dev-worker-scratch: binding worker to $$url"; \
	  DATABASE_URL="$$url" .venv/bin/python -m app.worker

proof-reminders: ## Run one §8 unapproved-proof reminder sweep (scheduled hourly in production)
	cd $(BACKEND_DIR) && .venv/bin/python -m app.reminders

asset-sweep: ## Run one §13.5 guest-asset retention sweep (scheduled daily in production)
	cd $(BACKEND_DIR) && .venv/bin/python -m app.assetsweep

# The sweep DELETES uploads and their bytes, and it opens its own connection — so `make asset-sweep`
# would sit on nibras_dev while dev-api-scratch serves nibras_scratch, and an acceptance walkthrough
# would either find nothing or reclaim the wrong database's files. Same URL derivation as
# dev-worker-scratch / scratch-reset, and the reason CONVENTIONS §3 asks for it is the same.
asset-sweep-scratch: ## Run one §13.5 asset sweep bound to the scratch DB (pair with dev-api-scratch)
	@cd $(BACKEND_DIR) && \
	  base="$$(sed -n 's/^DATABASE_URL=//p' .env 2>/dev/null | head -n1)"; \
	  url="$${SCRATCH_DATABASE_URL:-$$(printf '%s' "$$base" | sed 's|/[^/]*$$|/$(SCRATCH_DB_NAME)|')}"; \
	  if [ -z "$$url" ]; then \
	    echo "make asset-sweep-scratch: no DATABASE_URL in backend/.env and no SCRATCH_DATABASE_URL set" >&2; exit 2; \
	  fi; \
	  echo "asset-sweep-scratch: sweeping $$url"; \
	  DATABASE_URL="$$url" .venv/bin/python -m app.assetsweep

## --- Database ----------------------------------------------------------------

migrate: ## Apply Alembic migrations to head
	cd $(BACKEND_DIR) && .venv/bin/alembic upgrade head

seed: ## Load demo catalogue data into an explicit target (SEED_DATABASE_URL, or DATABASE_URL in backend/.env)
	@cd $(BACKEND_DIR) && \
	  url="$${SEED_DATABASE_URL:-$$(sed -n 's/^DATABASE_URL=//p' .env 2>/dev/null | head -n1)}"; \
	  if [ -z "$$url" ]; then \
	    echo "make seed: no target database. Set SEED_DATABASE_URL=... or DATABASE_URL in backend/.env" >&2; \
	    exit 2; \
	  fi; \
	  .venv/bin/python scripts/seed.py --database-url "$$url" $(SEED_ARGS)

# The delivery-city table alone (T42): edit DELIVERY_CITIES / OTHER_CITY_FEE_LYD in
# backend/scripts/seed.py, then run this. Unlike `make seed` it is safe on a shop with orders — it
# rewrites only the listed cities, "other city" and in-store pickup. A fee changed in
# Admin → Shipping for one of those cities is overwritten by it.
seed-shipping: ## Replace only the delivery cities and fees from backend/scripts/seed.py (safe over orders)
	@$(MAKE) --no-print-directory seed SEED_ARGS="--only-shipping $(SEED_ARGS)"

scratch-reset: ## Drop, recreate, migrate and seed the throwaway scratch DB (fresh state for a walkthrough)
	@cd $(BACKEND_DIR) && \
	  base="$$(sed -n 's/^DATABASE_URL=//p' .env 2>/dev/null | head -n1)"; \
	  url="$${SCRATCH_DATABASE_URL:-$$(printf '%s' "$$base" | sed 's|/[^/]*$$|/$(SCRATCH_DB_NAME)|')}"; \
	  if [ -z "$$url" ]; then \
	    echo "make scratch-reset: no DATABASE_URL in backend/.env and no SCRATCH_DATABASE_URL set" >&2; exit 2; \
	  fi; \
	  maint="$$(printf '%s' "$$url" | sed -e 's|+asyncpg||' -e 's|/[^/]*$$|/postgres|')"; \
	  echo "scratch-reset: resetting $$url"; \
	  psql "$$maint" -v ON_ERROR_STOP=1 \
	    -c "DROP DATABASE IF EXISTS $(SCRATCH_DB_NAME) WITH (FORCE);" \
	    -c "CREATE DATABASE $(SCRATCH_DB_NAME);"; \
	  DATABASE_URL="$$url" .venv/bin/alembic upgrade head; \
	  .venv/bin/python scripts/seed.py --database-url "$$url"

## --- API contract ------------------------------------------------------------

# The OpenAPI schema as a **committed file** (SPEC §16), regenerated from the live app. It is the
# document the frontend's Zod mirrors are checked against, and the one §16's Bruno collection is
# generated from. Committing it rather than generating it at test time is what makes a backend
# contract change show up as a reviewed diff instead of a surprise in a customer's browser.
# Run it after any change to a Pydantic response model, a route, or a status code.
# Both artefacts, in order: the collection is generated FROM openapi.json, so regenerating one
# without the other is how they drift (`tests/test_bruno_collection.py` catches it and says so).
openapi: ## Regenerate the committed openapi.json + the §16 Bruno collection
	cd $(BACKEND_DIR) && .venv/bin/python scripts/dump_openapi.py
	cd $(BACKEND_DIR) && .venv/bin/python scripts/gen_bruno.py

# The T20 drift check on its own — the fast loop while fixing a contract change. Both halves also
# run inside `make test` (the first under `test-api`, the second under `test-web`), so `make test`
# is red on drift without this target; this one just skips the other 2 000 tests.
contract: ## Check the Zod mirrors + Bruno collection against openapi.json (`make test` runs these too)
	cd $(BACKEND_DIR) && .venv/bin/python -m pytest tests/test_openapi_contract.py tests/test_bruno_collection.py -q
	cd $(FRONTEND_DIR) && npx vitest run lib/contract lib/api/contract.test.ts

## --- Backup ------------------------------------------------------------------

# The §16 nightly dump, run by hand. `--check` restores what it just wrote into a throwaway
# database and compares it, so this is also the restore drill: an unverified backup is worse than
# none. Production runs the same script from deploy/nibras-backup.timer.
# Target: DATABASE_URL, else backend/.env. Output: BACKUP_DIR, else ./backups (git-ignored).
backup: ## Dump the database, rotate old dumps, and verify the dump restores
	$(BACKEND_DIR)/scripts/backup_db.sh --check

## --- Build -------------------------------------------------------------------

build: build-web ## Build production artefacts (frontend). Backend is not compiled.

# `build:budget` is `next build` plus the SPEC §14 bundle-budget check on the way out, and it
# **fails the build** when /configure goes over (phase-5 T14 / Q14 — see frontend/bundle-budget.json
# for the numbers and the reasoning). `npm run build` remains a plain unchecked build.
build-web: ## Production build of the Next.js frontend (next build + the §14 bundle budget)
	cd $(FRONTEND_DIR) && npm run build:budget

# The other half of the §14 "interactive within 3 s on a mid-range Android over 4G" check: a
# mobile-throttled Lighthouse run, deliberately NOT a dev dependency and NOT part of `make test`.
# It needs a Chrome on the box, it is not reproducible across machines, and a number measured on a
# desktop over localhost would be worth nothing — so it is run on demand and its result recorded,
# with the real-device measurement handed to the shop (phase-5 Q14, alongside the Q2 Safari/iOS
# gate). Needs a production build already serving: `make build-web` then `cd frontend && npm start`.
lighthouse-configure: ## Mobile-throttled Lighthouse run against /ar/configure (needs Chrome + a running `npm start`)
	npx --yes lighthouse "$(LIGHTHOUSE_URL)" \
	  --form-factor=mobile --screenEmulation.mobile --throttling-method=simulate \
	  --only-categories=performance --quiet --chrome-flags="--headless --no-sandbox"

# The §15 "load check on the configurator" (phase-7 T24, Q15 / D44): p50/p95/p99 and an error rate
# for `GET /configurator/config` and `POST /pricing/quote`, the two endpoints the editor leans on.
# It **exits non-zero** when p95 goes over the target or any request errors, so it is a gate rather
# than a printout. Like `lighthouse-configure` it is on demand and deliberately NOT in `make test`:
# it needs a running API, and a latency measured on a dev laptop over loopback is not the number
# the shop's VPS will produce — what `make test` must stay is fast and hermetic.
#
# **This target starts its own API, with the §13.4 quote budget raised.** That is the whole reason
# it exists rather than being a line in the RUNBOOK: `quote_rate_limit_max` is 60 per 60 s **per
# IP** and a load check is one IP, so the sanctioned run against `make dev-api` would 429 after the
# first second and report a 100 % error rate that looks exactly like a broken server. Raised, not
# disabled — the script still counts and names any 429 it sees. Same disposition as test-e2e's.
#
# **It runs $(WEB_CONCURRENCY) uvicorn workers, matching deploy/nibras-api.service.** A load check
# against the single-process dev server measures a server nobody deploys, and the difference is not
# cosmetic: the quote path is CPU-bound (see below), so worker count is the first-order term in
# every number this prints. The default matches that unit file's own `Environment=` fallback, so
# the two move together — change one and change the other.
#
# Bound to $(SCRATCH_DB_NAME): this places no order, but it quotes hundreds of times against live
# rows and CONVENTIONS §3 keeps load off `nibras_dev`. Run `make scratch-reset` first if it is cold.
loadcheck: ## §15 load check on the configurator (p95/error gate; starts its own scratch API)
	@if python3 -c "import socket, sys; sys.exit(0 if socket.socket().connect_ex(('$(API_HOST)', $(API_PORT))) == 0 else 1)"; then \
	  echo "make loadcheck: something is already listening on $(API_HOST):$(API_PORT)." >&2; \
	  echo "  This target starts an API with QUOTE_RATE_LIMIT_MAX raised; a default-limited one" >&2; \
	  echo "  would 429 the run and report it as an error rate. Stop it and run this again," >&2; \
	  echo "  or point the script elsewhere: cd backend && .venv/bin/python scripts/loadcheck.py --base-url ..." >&2; \
	  exit 2; \
	fi
	@cd $(BACKEND_DIR); \
	  base="$$(sed -n 's/^DATABASE_URL=//p' .env 2>/dev/null | head -n1)"; \
	  url="$${SCRATCH_DATABASE_URL:-$$(printf '%s' "$$base" | sed 's|/[^/]*$$|/$(SCRATCH_DB_NAME)|')}"; \
	  if [ -z "$$url" ]; then \
	    echo "make loadcheck: no DATABASE_URL in backend/.env and no SCRATCH_DATABASE_URL set" >&2; exit 2; \
	  fi; \
	  echo "loadcheck: API on $$url ($(WEB_CONCURRENCY) workers, QUOTE_RATE_LIMIT_MAX=$(LOADCHECK_QUOTE_LIMIT))"; \
	  ( DATABASE_URL="$$url" \
	    QUOTE_RATE_LIMIT_MAX=$(LOADCHECK_QUOTE_LIMIT) \
	    .venv/bin/uvicorn app.main:app --workers $(WEB_CONCURRENCY) \
	      --host $(API_HOST) --port $(API_PORT) --log-level warning ) & \
	  api=$$!; \
	  trap 'kill $$api 2>/dev/null; wait $$api 2>/dev/null' EXIT INT TERM; \
	  for _ in $$(seq 1 60); do \
	    curl -sf "http://$(API_HOST):$(API_PORT)/health" >/dev/null && break; \
	    sleep 1; \
	  done; \
	  if ! curl -sf "http://$(API_HOST):$(API_PORT)/health" >/dev/null; then \
	    echo "make loadcheck: the API never came up healthy on $(API_HOST):$(API_PORT)" >&2; exit 1; \
	  fi; \
	  .venv/bin/python scripts/loadcheck.py --base-url "http://$(API_HOST):$(API_PORT)" $(LOADCHECK_ARGS)

## --- Quality -----------------------------------------------------------------

test: test-api test-web ## Run all tests

test-api: ## Run the backend test suite (incl. DB tests; needs nibras_test)
	@cd $(BACKEND_DIR) && .venv/bin/python -m pytest; code=$$?; \
	if [ $$code -eq 5 ]; then \
	  echo "No tests collected yet — Phase 1 tests land with auth and migrations."; \
	  exit 0; \
	fi; exit $$code

test-web: ## Run the frontend unit tests (pure modules; no browser needed)
	cd $(FRONTEND_DIR) && npm test

test-fast: ## Run only the DB-free unit tests (no Postgres required)
	cd $(BACKEND_DIR) && .venv/bin/python -m pytest -m "not db"

# The SPEC §14 browser harness (phase-6 T11; Q17 keeps it out of `make test`, which stays the fast
# hermetic gate). This target owns the whole world the specs need, for two reasons that are not
# stylistic:
#
#  * it rebuilds the frontend, because `NEXT_PUBLIC_API_BASE_URL` and every component are inlined
#    at build time. A harness run against a stale `.next` would report yesterday's frontend as
#    green — which would defeat the one thing these specs exist to catch. `build-web` is invoked
#    from the recipe rather than named as a prerequisite so the port check below can refuse the
#    run *before* spending a minute on a build it is going to throw away.
#  * it starts the API itself, bound to $(SCRATCH_DB_NAME), because the specs place real orders and
#    CONVENTIONS §3 keeps data-mutating runs off `nibras_dev`. Both API targets bind the same
#    host/port, so a harness that trusted whatever was listening could not tell the two apart —
#    refusing a busy port is what turns that convention into a guarantee.
#
# No worker is needed: these paths place an order, they never render a production artefact.
# Playwright serves the build on :3000 itself (see frontend/playwright.config.ts).
# **The §13.4 personalisation budget is raised for this API and only this one** (phase-7 T23).
# It is 20 requests per 60 s **per client IP**, and the whole suite is one Playwright worker on
# 127.0.0.1: the three class specs and their @mobile twins share one counter, and the desktop
# project finishes inside a single window. Measured at T23, the suite made exactly 20 limited
# requests — sitting on the ceiling, where the next assertion anyone added would tip it over and be
# reported as a 90-second `waitForResponse` timeout with no mention of a 429 anywhere. What §13.4
# bounds is one abuser, not twenty-three browser tests behind one address, and the limiter itself is
# pinned where it belongs: `tests/test_personalization_api.py::test_rows_endpoint_is_rate_limited`.
# Raised, not disabled — a runaway refetch loop still exhausts 200.
test-e2e: ## Playwright checkout + configurator specs (§14); resets the scratch DB and runs its own API
	@if python3 -c "import socket, sys; sys.exit(0 if socket.socket().connect_ex(('$(API_HOST)', $(API_PORT))) == 0 else 1)"; then \
	  echo "make test-e2e: something is already listening on $(API_HOST):$(API_PORT)." >&2; \
	  echo "  These specs place orders, so they must run against $(SCRATCH_DB_NAME) (CONVENTIONS §3)," >&2; \
	  echo "  and this target starts that API itself. Stop 'make dev-api' and run it again." >&2; \
	  exit 2; \
	fi
	@$(MAKE) --no-print-directory build-web
	@$(MAKE) --no-print-directory scratch-reset
	@cd $(BACKEND_DIR); \
	  base="$$(sed -n 's/^DATABASE_URL=//p' .env 2>/dev/null | head -n1)"; \
	  url="$${SCRATCH_DATABASE_URL:-$$(printf '%s' "$$base" | sed 's|/[^/]*$$|/$(SCRATCH_DB_NAME)|')}"; \
	  if [ -z "$$url" ]; then \
	    echo "make test-e2e: no DATABASE_URL in backend/.env and no SCRATCH_DATABASE_URL set" >&2; exit 2; \
	  fi; \
	  echo "test-e2e: API on $$url"; \
	  ( DATABASE_URL="$$url" \
	    WEB_REVALIDATE_SECRET="$${E2E_REVALIDATE_SECRET:-e2e-revalidate-secret}" \
	    PERSONALIZATION_RATE_LIMIT_MAX=200 \
	    .venv/bin/uvicorn app.main:app \
	      --host $(API_HOST) --port $(API_PORT) --log-level warning ) & \
	  api=$$!; \
	  trap 'kill $$api 2>/dev/null; wait $$api 2>/dev/null' EXIT INT TERM; \
	  for _ in $$(seq 1 60); do \
	    curl -sf "http://$(API_HOST):$(API_PORT)/health" >/dev/null && break; \
	    sleep 1; \
	  done; \
	  if ! curl -sf "http://$(API_HOST):$(API_PORT)/health" >/dev/null; then \
	    echo "make test-e2e: the API never came up healthy on $(API_HOST):$(API_PORT)" >&2; exit 1; \
	  fi; \
	  cd ../$(FRONTEND_DIR) && npm run test:e2e

lint: lint-api lint-web ## Lint backend + frontend

lint-api: ## Lint Python (ruff check + format check)
	cd $(BACKEND_DIR) && .venv/bin/ruff check . && .venv/bin/ruff format --check .

# `tsc --noEmit` rides along with eslint because eslint does not typecheck: a TypeScript-strict
# project (CLAUDE.md) whose only gate is eslint can — and did, until Phase-5 T15 — carry a type
# error on `main` indefinitely. Tests do not catch it either; vitest transpiles without checking.
lint-web: ## Lint the frontend (eslint + tsc --noEmit)
	cd $(FRONTEND_DIR) && npm run lint && npm run typecheck

# Best-effort lint of changed files; used by the editor PostToolUse hook.
# Never hard-fails so it cannot block an edit.
lint-changed: ## Lint only files changed vs HEAD (best effort)
	@py=$$(git diff --name-only --diff-filter=ACM HEAD -- 'backend/*.py' 'backend/**/*.py'); \
	if [ -n "$$py" ] && [ -x $(RUFF) ]; then $(RUFF) check $$py || true; fi; \
	web=$$(git diff --name-only --diff-filter=ACM HEAD -- 'frontend/**/*.ts' 'frontend/**/*.tsx'); \
	if [ -n "$$web" ] && [ -d $(FRONTEND_DIR)/node_modules ]; then \
	  rel=$$(echo "$$web" | sed 's#^frontend/##'); \
	  (cd $(FRONTEND_DIR) && npx --no-install eslint $$rel) || true; \
	fi

format: ## Auto-format backend + frontend
	cd $(BACKEND_DIR) && .venv/bin/ruff format . && .venv/bin/ruff check --fix .
	cd $(FRONTEND_DIR) && npm run format

## --- Housekeeping ------------------------------------------------------------

clean: ## Remove build/venv/cache artefacts
	rm -rf $(VENV) $(BACKEND_DIR)/*.egg-info $(BACKEND_DIR)/.ruff_cache \
	       $(BACKEND_DIR)/.mypy_cache $(BACKEND_DIR)/.pytest_cache
	rm -rf $(FRONTEND_DIR)/node_modules $(FRONTEND_DIR)/.next
