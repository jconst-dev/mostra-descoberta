# Development

## Prerequisites

- Python 3.12
- Node.js 22 (or Docker, see below)
- PostgreSQL 16 (a container is enough)

## Setup

```bash
# Database for development and tests
docker run -d --name md-pg -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=mostra_test \
  -p 127.0.0.1:55432:5432 postgres:16-alpine
docker exec md-pg createdb -U test mostra_dev

# Backend
python3.12 -m venv .venv
.venv/bin/pip install -e "backend[dev]"
cd backend
export MD_DATABASE_URL=postgresql+psycopg://test:test@127.0.0.1:55432/mostra_dev
../.venv/bin/alembic upgrade head
../.venv/bin/python -m app.cli create-admin --email you@example.org --name "Your Name"
../.venv/bin/python -m app.cli seed-demo completo          # optional demo event (see list below)
../.venv/bin/uvicorn app.main:create_app --factory --reload # http://localhost:8000/api/docs

# Frontend (second terminal): Vite proxies /api to localhost:8000
cd frontend && npm ci && npm run dev                        # http://localhost:5173
```

Demo scenarios (`seed-demo <name>`): `completo`, `antes-da-mostra`, `inicio`, `ranking`, `sem-ranking`,
`selos`, `onibus`, `lotado`, `fim-da-mostra`. The command prints the passport codes and stand tokens
it created.

Without a local Node.js, run any npm command through Docker:

```bash
docker run --rm -u $(id -u):$(id -g) -e HOME=/tmp -v $PWD/frontend:/w -w /w node:22-alpine npm run build
```

## Checks

```bash
# Backend (tests use MD_TEST_DATABASE_URL, default postgresql+psycopg://test:test@127.0.0.1:55432/mostra_test;
# the test database is wiped)
cd backend
../.venv/bin/ruff check . && ../.venv/bin/ruff format --check . && ../.venv/bin/pyright
../.venv/bin/python -m pytest -q --cov=app --cov-branch

# Characterization of the original system (repository root)
.venv/bin/python -m pytest -q tests/legacy

# Frontend
cd frontend && npm run typecheck && npm run lint && npm test && npm run build
```

### End-to-end (Playwright)

The E2E suite runs against a live server that serves the built SPA:

```bash
docker exec md-pg createdb -U test mostra_e2e
cd backend && export MD_DATABASE_URL=postgresql+psycopg://test:test@127.0.0.1:55432/mostra_e2e
../.venv/bin/alembic upgrade head
echo 'e2e-password-123' | ../.venv/bin/python -m app.cli create-admin --email e2e-admin@example.org --name E2E --password-stdin
MD_STATIC_DIR=../frontend/dist ../.venv/bin/uvicorn app.main:create_app --factory --port 8000 &
cd ../frontend && npx playwright install chromium && npm run e2e
```

It runs on mobile, tablet and desktop viewports and covers:
- the visitor flow (activation by link, scan link, evaluation, duplicate refusal, challenge completion);
- the team page;
- organizer login, including a wrong password;
- an invalid passport code;
- keyboard-only use (skip link, activation, organizer login) with no browser console errors;
- a notice and a raffle draw reaching the visitor.

When the browser runs in a container (for example `mcr.microsoft.com/playwright`), start uvicorn with
`--host 0.0.0.0`, add `host.docker.internal` to `MD_ALLOWED_HOSTS` and set
`E2E_BASE_URL=http://host.docker.internal:8000`.

## Load testing

See [performance.md](performance.md) and `backend/tools/loadtest.py`.

## Conventions

- **Business rules** live in `modules/<area>/service.py`. Routers validate, authorize and serialize.
- **Schema changes** need a new Alembic revision (`alembic revision --autogenerate -m "…"`), reviewed by
  hand. `alembic check` must stay clean.
- **Language.** User-facing messages are Portuguese (pt-BR); code, comments and documentation are English.
- **Tests.**
  - Every rule change needs a test.
  - Concurrency rules need a test with real threads against PostgreSQL.
  - Tests must not be weakened to pass.
