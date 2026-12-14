# Mostra em Descoberta

[Português](README.pt-BR.md)

A platform to run science fairs as a game. Each visitor gets an anonymous **passport** card. They visit
the stands, scan each project's QR code, and rate it on the project's criteria. Each rating earns
signatures and badges. The organization runs passport delivery, bus calls, raffles, notices and results
in real time; each project team sees its own feedback.

<p>
  <img src="docs/screenshots/visitor-progress.png" alt="Visitor progress, badges and evaluated projects" width="260">
  <img src="docs/screenshots/visitor-stand.png" alt="Evaluation form for a stand" width="260">
</p>
<img src="docs/screenshots/admin-indicators.png" alt="Organizer indicators" width="800">

## Features

- **Visitors:**
  - no sign-up and no personal data;
  - activation by the card's QR code or by typing its code;
  - QR scanner with a manual fallback;
  - progress and the main challenge, 9 badges;
  - a project map, notices, and prizes won.
- **Evaluation:**
  - one per passport and project, 1–5 per criterion;
  - safe retries;
  - versioned and weighted criteria;
  - a separate jury evaluation.
- **Organization:**
  - multiple events, each with a lifecycle: draft, open, closed, archived;
  - users with roles: organizer, attendant, judge, team;
  - batch passport issuing and printable cards;
  - a delivery desk where two attendants never get the same card;
  - revocation;
  - schools and classes, and bus calls that pause the visitors concerned;
  - projects, courses, and printable posters with QR codes;
  - ranking with configurable eligibility and publication;
  - raffles, notices, indicators;
  - CSV, XLSX and PDF exports;
  - audit trail.
- **Teams:** a private link to their own project's results and export.
- **Realtime** updates over Server-Sent Events, and an installable PWA shell.
- **Migration** from the original single-file system, with reconciliation (see
  [docs/legacy.md](docs/legacy.md)).

## Architecture

```mermaid
flowchart LR
  B["Phones and desktops<br/>React SPA + service worker"] -->|HTTPS| P[Reverse proxy]
  P --> A["FastAPI<br/>API + SSE + static SPA"]
  A --> D[(PostgreSQL 16)]
```

**Stack.**
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic 2, PostgreSQL 16.
- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS 4.
- **Tests:** pytest, Vitest, Playwright.
- **Deployment:** Docker Compose; Caddy is optional, for automatic HTTPS.

No paid services or CDNs are needed. See [docs/architecture.md](docs/architecture.md).

## Quick start (Docker Compose)

Prerequisites: Docker Engine with the Compose plugin.

```bash
git clone https://github.com/itsuki-ALMA/mostra-descoberta.git
cd mostra-descoberta
cp .env.example .env                 # edit: POSTGRES_PASSWORD, MD_PUBLIC_BASE_URL, MD_ALLOWED_HOSTS
docker compose build
docker compose up -d db
docker compose run --rm app alembic upgrade head
docker compose run --rm app python -m app.cli create-admin --email you@example.org --name "Your Name"
docker compose up -d app
```

| Address | Purpose |
|---|---|
| `http://127.0.0.1:8000/admin` | organization: sign in, create an event, issue passports, register projects, print posters |
| `http://127.0.0.1:8000/` | visitors (normally opened from the QR on the card) |

- **Phones and camera.** The camera scanner needs HTTPS. Set `MD_DOMAIN` and run
  `docker compose --profile https up -d` for automatic certificates, or follow the LAN trial setup in
  [docs/operations.md](docs/operations.md).
- **Stop.** `docker compose down`. Data stays in the `db-data` volume.
- **Back up.** `deploy/backup.sh`. Restore with `deploy/restore.sh <file> --yes`.

The production image refuses to start with insecure settings; see
[docs/security.md](docs/security.md).

## Development

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e "backend[dev]"
cd frontend && npm ci
```

[docs/development.md](docs/development.md) covers:
- the local database;
- demo data (`python -m app.cli seed-demo completo`);
- the dev servers;
- all checks.

| Suite | Result for v1.0 |
|---|---|
| Backend (pytest, PostgreSQL) | 116 tests, 93% line+branch coverage |
| Characterization of the original system | 43 tests |
| Frontend unit (Vitest) | 8 tests |
| End-to-end (Playwright, mobile + tablet + desktop) | 15 (5 flows × 3 screen sizes) |

## Performance

Measured on one machine (8 cores, 4 workers, PostgreSQL on the same host); details in
[docs/performance.md](docs/performance.md).

| Scenario | Result |
|---|---|
| 1,000 visitors with 20–60 s between actions, arrivals over 2 min | reads p95 51 ms, writes p95 120 ms, 0 errors |
| Same, all 1,000 activating in the same second | 0 errors, but activation p95 about 14 s while the burst queues |
| 10,000 visitors, 300 projects, 100,000 evaluations, 50 clients | 216 req/s, reads p95 528 ms, writes p95 710 ms, 0 errors |
| Same, 200 clients | 197 req/s (CPU-saturated), p95 about 4 s, 0 errors |

No evaluation was lost or duplicated in any run.

## Security and privacy

- Visitors are identified only by the anonymous code on their card. The system stores no names,
  e-mails or phone numbers of visitors, and logs carry no client IPs.
- Team names are public: avoid full names of students, many of whom are minors.
- Sessions use HttpOnly cookies with CSRF protection. Organizer passwords are hashed with Argon2.
  Login, card and team-code guessing are rate-limited.
- Every query is scoped to an event, and permissions are checked on the server.

Details and the vulnerability reporting process: [docs/security.md](docs/security.md) and
[SECURITY.md](SECURITY.md).


## Documentation

- [Business rules](docs/business-rules.md)
- [API](docs/api.md)
- [Architecture](docs/architecture.md)
- [Operations, backup and troubleshooting](docs/operations.md)
- [Security and privacy](docs/security.md)
- [Performance](docs/performance.md)
- [Original system and migration](docs/legacy.md)
- [Roadmap](docs/roadmap.md)
- [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md)
- [Third-party software](THIRD_PARTY.md)

## Limitations

- **Network.** An evaluation needs a connection. Nothing is queued offline.
- **Capacity** is about 200 req/s with 4 workers on the test machine. Hundreds of visitors scanning in the same second wait several seconds; see [docs/performance.md](docs/performance.md).
- **Stand QR codes** are printed in public; they identify a project but do not prove presence.

## Author

Alex Constantino ([itsuki-ALMA](https://github.com/itsuki-ALMA))

## License

[MIT](LICENSE) © 2026 Alex Constantino. Third-party components keep their own licenses: see
[THIRD_PARTY.md](THIRD_PARTY.md).
