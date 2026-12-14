# Architecture

```mermaid
flowchart LR
  subgraph Browser["Browser (phone or desktop)"]
    V["Visitor app /"]
    T["Team page /equipe"]
    A["Admin /admin"]
    SW["Service worker<br/>(app shell only)"]
  end
  P["Reverse proxy<br/>HTTPS (e.g. Caddy)"]
  subgraph App["FastAPI process(es)"]
    MW["Middleware<br/>request id, security headers,<br/>body limit, host check, admission"]
    API["/api/v1 routers"]
    SVC["Domain services<br/>events, passports, projects,<br/>evaluations, gamification, ranking,<br/>schools, raffles, notifications, reports"]
    SSE["SSE stream<br/>/events/{id}/stream"]
    SPA["Static SPA (frontend/dist)"]
  end
  DB[("PostgreSQL 16")]
  V & T & A --> P --> MW
  MW --> API --> SVC --> DB
  MW --> SSE -->|poll feed_items| DB
  MW --> SPA
```

## Backend (`backend/app`)

| Layer | Contents |
|---|---|
| `core/` | settings (`MD_*` env), errors and error envelope, JSON logging with redaction, middleware, password and token helpers, PostgreSQL-backed rate limiter |
| `database/` | SQLAlchemy 2 models, engine and session (`get_db`; services commit explicitly) |
| `modules/<area>/service.py` | business rules, no HTTP |
| `modules/<area>/api.py` | FastAPI routers: validation (Pydantic), authorization, response models |
| `importer/` | legacy SQLite importer + transcription of the legacy rules used for reconciliation |
| `devseed.py` | the nine demonstration scenarios, built through the importer |
| `cli.py` | `create-admin`, `purge`, `import-legacy`, `seed-demo` |
| `migrations/` | Alembic (schema is created and changed only by migrations) |

Decisions:

- **Synchronous SQLAlchemy with explicit transactions.**
  - Every mutation commits inside its service call.
  - Concurrency-sensitive paths use row locks (`FOR SHARE`/`FOR UPDATE` with `populate_existing`),
    `SKIP LOCKED` (passport hand-out) and per-event advisory locks (pioneer order, raffles).
  - Unique constraints are the last line of defence.
- **Same-event integrity in the schema.** Composite foreign keys `(event_id, id)` make a cross-event
  reference impossible, not just unchecked.
- **Admission control.** Each process admits at most `MD_DB_POOL_SIZE` API requests at once; the rest
  wait in the event loop. This removes the pool/threadpool deadlock found under load (see
  [performance.md](performance.md)).
- **Realtime without extra infrastructure.**
  - Domain events are written to `feed_items` in the same transaction as the change.
  - The SSE endpoint polls that table each second per stream, filtered by audience, and supports
    `Last-Event-ID` resume.
  - No message broker is needed, and nothing is lost across restarts or workers.
- **Exact arithmetic for eligibility.** PostgreSQL numeric sums + Python `Fraction`. Rounding happens
  only for display and ordering, as in the original system.

## Frontend (`frontend/src`)

React 19 + TypeScript + Vite + Tailwind 4, one bundle with path-based entry points:

| Path | Module | Notes |
|---|---|---|
| `/`, `/avaliar` | `visitor/` | activation (`#p=` fragment or typed code), progress, badges, QR scanner (`jsqr`, camera) with manual fallback, evaluation form with local draft (scores only), project map, notices, bus-call pause |
| `/equipe` | `team/` | team code from `#t=` fragment, own results, CSV export |
| `/admin` | `admin/` (lazy-loaded) | login, event selector, role-aware panels |

- `api.ts` adds the CSRF header and maps the error envelope.
- `hooks.ts` provides data loading, the SSE subscription with backoff, and online state.
- The service worker caches only the app shell and hashed assets, and never `/api`. An evaluation
  counts only when the server confirms it.

## Data model (main tables)

`users`, `auth_sessions`, `events`, `event_memberships`, `courses`, `schools`, `school_classes`,
`projects`, `evaluation_schemes`, `criteria`, `passports`, `passport_reservations`, `evaluations`,
`evaluation_scores`, `badge_definitions`, `badge_awards`, `alerts`, `notifications`,
`notification_reads`, `raffle_draws`, `feed_items`, `audit_entries`, `rate_limit_buckets`.
