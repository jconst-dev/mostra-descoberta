# Legacy system and migration

The original single-file application now lives in [`legacy/`](../legacy/) as a read-only reference. It is not used by v1. Its behaviour is pinned by the characterization tests in `tests/legacy/`, and its data is migrated with `python -m app.cli import-legacy` (see [operations.md](operations.md)).

Baseline: commit `c39a8d5f340cc57166b3121c2ea57248e238c04b` on `main`.
Python 3.12.3 (system), SQLite (stdlib). The legacy has no third-party dependencies.

Local, untracked runtime data, which this work must not modify (SHA-256 recorded on 2026-12-14):

| File | SHA-256 |
|---|---|
| `mostra.db` | `dfa51fc3f60db1a2506db9f8fbf763009ba6c4608a93a7cfaa7e2dae4a8993fe` |
| `backups/mostra-20261105-105752.db` | `5d1bd94b318d172c7117bff6fa743efc5ebb6afda03470e3b823f22de6164bf9` |

There are also `.server.pid` and an empty `server.log`. All are ignored by `.gitignore`.

## Structure

| File | Lines | Role |
|---|---|---|
| `legacy/server.py` | 668 | `ThreadingHTTPServer` + `BaseHTTPRequestHandler`, schema with ad-hoc `ALTER TABLE` migrations, all business rules |
| `legacy/seed.py` | 401 | 9 scenarios; deletes and recreates `mostra.db` after backing it up to `backups/` |
| `legacy/static/index.html` | 252 | Visitor: activation, progress, badges, project locations, evaluation form |
| `legacy/static/admin.html` | 635 | Organization: indicators, passports and delivery, raffle, schools/bus, ranking, courses, projects, posters with QR |
| `legacy/static/equipe.html` | 79 | Team page (polling) |
| `static/infinite.js`, `style.css` | 141 | Infinite list, styles |
| `Procfile` | 1 | `python seed.py ${SEED_CENARIO:-completo} --se-vazio; python server.py`: **seeded production at startup** (removed; kept in Git history) |
| `restart.sh` | 8 | `nohup` restart with a PID file (removed; kept in Git history) |

## Tables

`projects(code PK, title, team, summary, criteria JSON, course_id, location, token UNIQUE, team_token UNIQUE)` ·
`passports(code PK, created, school_id, class_id, activated)` · `schools(id, name UNIQUE)` ·
`classes(id, school_id, name, UNIQUE(school_id,name))` · `alerts(id, school_id, class_id NULL, message, created, ended)` ·
`raffles(id, passport, prize, pickup, created, claimed)` · `courses(id, name UNIQUE)` · `admin(id=1, pin)` ·
`settings(key, value REAL)` · `evaluations(id, passport, project, scores JSON, total, created, UNIQUE(passport,project))`.
Timestamps are `datetime('now','localtime')` strings without a time zone. Foreign keys are declared, but `PRAGMA foreign_keys` is never enabled, so they are not enforced.

## Routes

Admin authentication is the `X-Admin-Pin` header compared with `admin.pin`.

| Method | Route | Auth | Behaviour |
|---|---|---|---|
| GET | `/`, `/passaporte`, `/avaliar/<token>` | — | `index.html` |
| GET | `/admin` · `/equipe/<t>` · `/static/<f>` | — | admin / team pages, static files (basename only) |
| GET | `/api/projects?passport=` | passport in query string or PIN | public project list (no tokens) |
| GET | `/api/equipe/<team_token>` | team token in URL | own project: counts, means (2 decimals), anonymous records, **all** active alerts |
| GET | `/api/estande/<token>?passport=` | passport in query string | project for the evaluation form |
| GET | `/api/passports/<code>` | code is the credential | progress, badges, alerts, prizes |
| GET | `/api/admin/passports/versao` | PIN | polling fingerprint + reserved codes |
| GET | `/api/admin/passports` | PIN | all passports (N+1: `passport_data` for each) |
| GET | `/api/admin/projects` | PIN | projects + tokens + means + eligibility + records with passport codes |
| GET | `/api/admin/indicador` · `settings` · `alerts` · `sorteios` · `schools` · `courses` | PIN | reads |
| POST | `/api/passports/<code>/ativar` | — | sets `activated` if null (idempotent) |
| POST | `/api/admin/passports/<code>/reservar\|liberar` | PIN | in-memory reservation, 180 s; `renovar` extends it; refused if activated |
| POST | `/api/passports` | PIN | issues 1–500 `MD-XXXXX` codes (32-character alphabet, no 0/O/1/I) |
| POST | `/api/admin/courses` · `schools` · `classes` | PIN | create/rename (`id`), 409 on duplicate name |
| POST | `/api/admin/pin` | PIN | new PIN with 4–8 digits |
| POST | `/api/admin/settings` | PIN | `min_avaliacoes≥1`, `1≤nota_minima≤5`, `min_avaliacoes_nota≥1` |
| POST | `/api/evaluate` | passport in body | see the evaluation rules below |
| POST | `/api/admin/passports/<code>/perfil` | PIN | free visitor or school/class (class required if the school has more than one; auto-assigned if it has one) |
| POST | `/api/admin/sorteios` | PIN | draws `secrets.choice` from the pool |
| POST | `/api/admin/sorteios/<id>/retirado\|desfazer` | PIN | sets or clears `claimed` |
| POST | `/api/admin/alerts` · `/api/admin/alerts/<id>/encerrar` | PIN | bus call / end it |
| POST | `/api/admin/projects` | PIN | upsert; keeps tokens; refuses a criteria **count** change once evaluated |
| POST | `/api/admin/projects/<code>/novo-codigo\|novo-acesso-equipe` | PIN | rotate the stand token / team token |
| DELETE | `/api/admin/schools/<id>` · `classes/<id>` · `courses/<id>` | PIN | detaches passports and projects, deletes alerts |
| DELETE | `/api/admin/projects/<code>` | PIN | deletes the project **and its evaluations** |

## Business rules (characterized)

- **Evaluation:** the passport must exist, the stand token must exist, and there must be no active alert for the passport's school/class (`423`). Scores must be a list with exactly one integer 1–5 per criterion. Only one evaluation per passport/project is allowed (`409`, which returns the unchanged passport). The response includes `pontos=sum` and the newly earned badges.
- **Badges** (`compute_badges`, `META=3`). They depend only on the set of evaluated projects: primeira ≥1; conheca3 ≥3 (main badge); explorador ≥5; maratonista ≥10; ponte ≥2 distinct courses; multi ≥3; curso = all projects of a course that has at least 2; pioneiro = among the first 10 passports to complete 3 evaluations, ordered by the **id** of the 3rd evaluation; mostra = evaluated every project. Projects without a course count for no course.
- **Ranking** (`/api/admin/projects` + `ranking()` in `admin.html`): `mean = sum(total)/(n·criteria_count)`. A project is eligible if `n ≥ min_avaliacoes` (10) **or** (`n ≥ min_avaliacoes_nota` (4) **and** `mean ≥ nota_minima` (4.5)), using the unrounded mean. Ordering: rounded mean (2 decimals) descending, then `n` descending. Equal rounded means share a position (1, 2, 2, 2, 5). There is a per-course filter. The plan's wording "N or more evaluations OR mean ≥ X" leaves out the legacy's extra minimum for the score rule, which is preserved.
- **Indicator:** completion percentage = passports with ≥3 evaluations / **all issued** passports (not only activated ones), 1 decimal place; goal fixed at 60%.
- **Raffle:** the pool is passports with ≥3 evaluations and no previous prize, so one prize per visitor. The default pickup location is "Balcão da organização". Claim and undo are idempotent overwrites with no audit trail.
- **Alerts:** a whole-school alert (`class_id NULL`) blocks every class; a class alert blocks only that class. Ending an alert restores evaluations. Visitors without a school are never blocked. Team pages receive all active alerts.
- **Team page:** own project only, no ranking, no passport codes.

## Defects and risks to fix in v1 (each pinned by a `LEGACY DEFECT` test)

| # | Item | Evidence |
|---|---|---|
| D1 | Shared PIN, public default `2026`, plain text, no rate limit, sent on every request | `test_default_pin_is_plaintext_2026`, `test_no_rate_limit_on_pin` |
| D2 | Credentials in URLs: `?passport=`, `/equipe/<team_token>`, `/?p=CODE` | `test_projects_require_passport_in_query_string` |
| D3 | Reservations live in process memory and are lost on restart; renewals have no owner | `test_reservations_are_in_memory` |
| D4 | Evaluation does not require activation | `test_evaluation_without_activation` |
| D5 | Booleans accepted as scores (`True` is an `int`) | `test_evaluation_accepts_booleans` |
| D6 | Criteria texts can be changed after evaluations exist (only the count is locked) | `test_save_project_and_criteria_mutability` |
| D7 | Rotating the team token of a nonexistent project returns 200 | `test_rotate_team_token_of_missing_project_reports_ok` |
| D8 | Invalid JSON becomes `{}`; no body size limit | `test_invalid_json_is_treated_as_empty` |
| D9 | QR library loaded from a CDN (`cdnjs qrcodejs 1.0.0`) | `admin.html:8` |
| D10 | `Procfile` seeds demo data on startup in production | `Procfile` |
| D11 | No automated tests; foreign keys not enforced; local time without a time zone; N+1 queries in the admin lists; no audit trail; no CSRF/CSP | static inspection |
| D12 | Stand token (5 characters) does not prove physical presence; it is a shared secret printed on a poster | rule, to document |
| D13 | Deleting a project deletes its evaluations, so history is lost | `do_DELETE` |
| D14 | Single event; one global set of settings | schema |

## Migration matrix: legacy → v1 → test

| Legacy | v1 module / endpoint | Equivalence test |
|---|---|---|
| PIN header | `auth`: individual users, Argon2id, session cookie, CSRF | D1 replaced; auth tests |
| `POST /api/passports` | `passports`: batch issue per event | emission clamp, alphabet |
| reservar/liberar | `passports`: persistent `PassportReservation` with holder and expiry | concurrency + restart tests |
| perfil | `passports` delivery: free or school/class | same validation rules |
| ativar | `passports` activation; states issued → delivered → activated, or revoked (reservation is a separate expiring lock) | idempotence, invalid transitions |
| `/api/passports/<code>` | visitor session from passport | progress/badges payload |
| `/api/projects`, `/api/estande/<t>` | `projects` public list; stand lookup with visitor session | no secrets exposed |
| `/api/evaluate` | `evaluations`: atomic, unique, idempotent, alerts, activation | validation, 409, 423, booleans rejected |
| `compute_badges` | `gamification`: declarative rules, idempotent awards | `selos` scenario equivalence |
| eligibility + `ranking()` | `ranking` service with explicit precision | `ranking` / `sem-ranking` equivalence |
| indicador | `reports` | same denominator, documented |
| schools/classes/courses | `schools`, `events` | integrity tests |
| alerts | `schools` alerts (bus calls) + notifications + realtime feed | `onibus` scenario |
| sorteios | `raffles` with eligible-population snapshot + audit | eligibility, one prize per visitor, claim/undo |
| project CRUD, tokens | `projects`; stand/team token rotation recorded in the audit trail | rotation tests |
| `/api/equipe/<t>` | team membership + session | own-project isolation |
| `seed.py` scenarios | `python -m app.cli seed-demo <scenario>` (refused in production), built through the importer | 9 scenarios rebuilt and reconciled |

Characterization suite: `tests/legacy/` (43 tests), run with `python -m pytest tests/legacy` from the repository root.

## How v1 resolves each defect

| # | Resolution |
|---|---|
| D1 | Individual accounts, Argon2id, rate-limited login, session cookie + CSRF |
| D2 | Credentials only in the URL fragment; never in query strings or paths sent to the server |
| D3 | Reservations stored in PostgreSQL with holder and expiry; `SKIP LOCKED` hand-out |
| D4 | Activation requires delivery; evaluation requires an activated passport |
| D5 | Strict integers only |
| D6 | Changing criteria after use creates a new scheme version |
| D7 | 404 for missing projects |
| D8 | Validated JSON bodies; 64 KiB limit |
| D9 | QR codes generated locally on the server (`segno`) and scanned locally in the browser (`jsqr`); no CDN |
| D10 | Demo data only through `seed-demo`, refused in production |
| D11 | 120+ automated tests, FKs, time zones per event, audit trail, CSRF/CSP |
| D12 | Documented: the stand token is a public poster code; rotation is available |
| D13 | Projects with evaluations can only be archived |
| D14 | Multiple events, each with its own settings |

