# SETUP — clean-machine install

Nibras Al-Ilm runs natively, **no Docker** (SPEC §1). This is a from-zero install on a
clean Linux/macOS machine. Windows users should use WSL2.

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

## 2. Create the database and role

Postgres role `nibras` and database `nibras_dev` (matches `DATABASE_URL` in `backend/.env.example`):

```bash
sudo -u postgres psql -c "CREATE ROLE nibras LOGIN PASSWORD 'nibras';"
sudo -u postgres psql -c "CREATE DATABASE nibras_dev OWNER nibras;"
# Separate throwaway database for the test suite (rolled back after every test):
sudo -u postgres psql -c "CREATE DATABASE nibras_test OWNER nibras;"
```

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

## 4. Install dependencies

```bash
make install
```

This creates the backend virtualenv at `backend/.venv` and installs the Python
dependencies, then runs `npm install` in `frontend/`.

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

## 7. Quality checks

```bash
make lint      # ruff (backend) + eslint (frontend)
make test      # pytest
```

## Make targets

Run `make help` for the full list: `install`, `dev-api`, `dev-web`, `migrate`, `seed`,
`test`, `lint`, `format`, `clean`.

> **Phase note:** this is a Phase-1 checkout. Targets marked "available from Tn" become
> functional as those tasks land; the toolchain targets (`install`, `lint`, `test`) work now.
