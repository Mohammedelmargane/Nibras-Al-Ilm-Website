# Nibras Al-Ilm

Arabic-first e-commerce and web-to-print platform with a graduation-stole configurator.
Arabic (RTL) is the primary language; English is secondary.

## Stack

- **Frontend:** Next.js 15 (App Router), React 19, TypeScript (strict), Tailwind (logical
  properties only), next-intl, TanStack Query, Zod. Fabric.js v6 (configurator, Phase 3).
- **Backend:** FastAPI (Python 3.12+), SQLAlchemy 2.0 async, Pydantic v2, Alembic,
  PostgreSQL 16, Redis, RQ.
- **No Docker.** Native dev via virtualenv + `next dev`; systemd + Caddy in production.

## Quickstart

See **[SETUP.md](SETUP.md)** for the full clean-machine install. In short:

```bash
cp backend/.env.example backend/.env        # then set SECRET_KEY, check DATABASE_URL / REDIS_URL
cp frontend/.env.example frontend/.env.local # optional — defaults match local dev
make install                                # backend venv + frontend node_modules
make migrate && make seed                   # database schema + demo data
make dev-api                                # API  → http://127.0.0.1:8000
make dev-web                                # web  → http://localhost:3000
```

Run `make help` for all developer commands.

## Repository layout

| Path | Purpose |
|---|---|
| `backend/` | FastAPI application, models, migrations, tests |
| `frontend/` | Next.js App Router storefront and admin |
| `docs/` | Specification, conventions, build state, decisions |
| `spike/` | Research spikes (Arabic canvas rendering) |

## Documentation

- **[docs/SPEC.md](docs/SPEC.md)** — full requirements.
- **[docs/BUILD_STATE.md](docs/BUILD_STATE.md)** — what is built and what is next.
- **[docs/CONVENTIONS.md](docs/CONVENTIONS.md)** — code conventions and the Hard Rules.
- **[docs/decisions/](docs/decisions/)** — architecture decision records (ADR-001: Arabic text).
- **[CLAUDE.md](CLAUDE.md)** — Hard Rules and working agreement.
