# Contributing

1. Open an issue describing the problem or proposal before large changes.
2. Set up the environment as described in [docs/development.md](docs/development.md).
3. Keep business rules in `backend/app/modules/<area>/service.py` and add tests for every rule change.
   Concurrency-sensitive changes need a test with real threads against PostgreSQL.
4. Schema changes go through a new Alembic revision; `alembic check` must stay clean.
5. Before opening a pull request, run:
   - `ruff check`, `ruff format --check`, `pyright` and `pytest` in `backend/`;
   - `pytest tests/legacy` at the repository root;
   - `npm run typecheck`, `npm run lint`, `npm test` and `npm run build` in `frontend/`.
6. Never commit real event data, `.env` files or credentials. Use `seed-demo` data in examples.

User-facing text is Portuguese (pt-BR); code, comments and documentation are English.
