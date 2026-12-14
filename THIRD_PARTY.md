# Third-party software

The project's own code is licensed under the [MIT License](LICENSE) (© 2026 Alex Constantino).

**Licensing assessment (v1.0.0):**
- **Ownership.** All code, the icon and the documentation in this repository were written for the
  project, and the Git history contains a single author.
- **No vendored code.** No third-party code or assets are copied into the repository. The original
  system (`legacy/`) only references the `qrcodejs` library through a CDN link; that library is not
  distributed here.
- **Compatibility.** All runtime dependencies are under permissive licenses compatible with MIT, except
  psycopg (LGPL-3.0-only). psycopg is installed from PyPI and used unmodified as a dynamically linked
  library, which LGPL permits in software under other licenses.
- **psycopg in the Docker image.** Its license text ships inside the image, in its package metadata, and
  its source is available from the psycopg project.
- **Demo data.** Demonstration data (`seed-demo`) is synthetic.

Runtime dependencies (versions pinned in `backend/pyproject.toml` and `frontend/package-lock.json`):

| Component | License |
|---|---|
| FastAPI, Starlette | MIT, BSD-3-Clause |
| Uvicorn | BSD-3-Clause |
| SQLAlchemy, Alembic | MIT |
| Pydantic, pydantic-settings | MIT |
| psycopg 3 (binary) | LGPL-3.0-only (used unmodified as a library) |
| argon2-cffi | MIT |
| openpyxl | MIT |
| ReportLab | BSD |
| segno | BSD-3-Clause |
| React, React DOM | MIT |
| jsQR | Apache-2.0 |
| Tailwind CSS, Vite (build time) | MIT |

Container images used by `compose.yaml`: PostgreSQL (PostgreSQL License), Caddy (Apache-2.0, optional),
Python and Node official images (build/runtime bases).
