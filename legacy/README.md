# Original system (reference only)

This folder keeps the original single-file implementation (Python standard library + SQLite + static
pages). It is **superseded by v1** and kept only:

- as the reference for the characterization tests (`tests/legacy/`);
- so old data can be inspected.

It is not deployed, and it is not maintained. Its known defects are listed in
[docs/legacy.md](../docs/legacy.md).

**Migrating data.** Use the v1 importer instead of running this server:
`python -m app.cli import-legacy /path/to/mostra.db --slug <slug> --name "<name>" --dry-run`.

**Running it.** It still runs with `python server.py`. It looks for `mostra.db` next to `server.py`,
and its admin PIN defaults to `2026`.

The old deployment files (`Procfile`, `restart.sh`, an empty `requirements.txt`) were removed: they only served the old hosting setup, and the `Procfile` loaded demo data in production. They remain in the Git history (commit `c39a8d5`).
