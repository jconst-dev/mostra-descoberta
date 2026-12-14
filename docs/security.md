# Security and privacy

How the platform protects accounts, visitors and results, and what operators must do on their side.
To report a vulnerability, see [SECURITY.md](../SECURITY.md).

## Data minimization

- **Visitors.** A visitor is an anonymous passport: a code printed on a card. No name, e-mail, phone or
  document is collected. The optional profile is the school and class, used for bus calls and raffles.
- **Staff.** Accounts store e-mail, display name and an Argon2id password hash.
- **Exports** carry no personal data of visitors. Raffle results show the passport code and the
  school/class.
- **Seeds and tests** use synthetic data only.

### Students and minors

Most visitors and project teams are students, often under 18. The design keeps them anonymous:

- **Passports.** They are bearer cards with no identity attached. The only profile is the school and
  class, chosen by staff at delivery.
- **Raffles.** Winners are announced by passport code, and the prize is handed over against the
  physical card.
- **Public text.** Project fields (title, team, summary, location) are public: visitors see them in the
  project list. The admin form warns against entering full names of students. Organizers should use a
  team name or first names only, with the school's consent rules in mind.
- **Logs.**
  - Access logs record no client IP address.
  - Rate-limit counters keep the IP for at most a day, until `purge` removes them.
  - Staff e-mail addresses are the only personal data stored for adults.
- **Deletion.** Removing an event's data after the fair is an organizer decision. Archiving keeps
  results; deleting an event (database administrator) removes its passports and evaluations.

## Authentication and sessions

| Principal | How it signs in | Session |
|---|---|---|
| Staff user | e-mail + password (≥ 12 characters, Argon2id, rehash on parameter change) | `md_session`, 12 h by default (`MD_SESSION_TTL_MINUTES`) |
| Visitor | passport code (QR or typed) | 3 days by default (`MD_VISITOR_SESSION_TTL_DAYS`) |
| Project team | team code `EQ-…`, shown once to the organization, stored only as SHA-256 | 3 days |

Session tokens:
- Opaque random values. Only their SHA-256 is stored.
- Sent in an `HttpOnly`, `SameSite=Lax` cookie. `Secure` is mandatory in production; the app refuses to
  start without it.
- Logout revokes the session.
- Changing a password revokes the user's other sessions.
- Revoking a passport ends its sessions, including open SSE streams within 30 s.
- Deactivating a user ends theirs.

Credentials travel in the URL **fragment**: `/#p=MD-…` for passports, `/equipe#t=EQ-…` for teams,
`/avaliar#t=…` for stands. Browsers never send the fragment to the server, so it never reaches proxy or
access logs. The page removes it from the address bar on load.

## CSRF, origin and browser hardening

- **CSRF.** Double-submit token: cookie `md_csrf` plus header `X-CSRF-Token`, whose hash is bound to the
  session. It is required on every authenticated unsafe request.
- **Origin.** `Origin`/`Referer` are checked on unsafe methods against `MD_ALLOWED_HOSTS` and
  `MD_CORS_ORIGINS`.
- **Host.** `TrustedHostMiddleware` rejects unknown `Host` headers.
- **Response headers:**
  - `Content-Security-Policy: default-src 'self'`. Scripts come from self only; no CDN and no inline
    script. Inline style attributes are allowed for progress bars.
  - `frame-ancestors 'none'` and `X-Frame-Options: DENY`.
  - `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.
  - `Permissions-Policy` allows the camera only for the site itself (QR scanning).
  - `Cross-Origin-Opener-Policy: same-origin`.
  - HSTS when cookies are secure.
- **Body size.** Requests over 64 KiB are refused with 413 (`MD_MAX_BODY_BYTES`).
- **XSS.** React escapes all text. The code has no `dangerouslySetInnerHTML`, `innerHTML` or `eval`.

## Brute force and abuse

Rate limits are stored in PostgreSQL, so they hold across workers and restarts:

| Key | Budget per 5 min | Counts |
|---|---|---|
| login, per account + IP | 10 | every attempt; reset on success |
| login, per IP | 50 | every attempt |
| passport activation, per IP | 30 | **wrong codes only**, so a school behind one IP can activate any number of valid cards |
| team access, per IP | 30 | wrong codes only |

Guessing is impractical on its own:
- Passport codes carry 40 random bits (`MD-` + 8 characters from a 32-symbol alphabet).
- Team codes carry 60 bits.
- Stand tokens (8 characters) are public by design: they are printed on posters. They only identify a
  project, and evaluating requires an activated passport.

**Behind a reverse proxy**, the client IP comes from `X-Forwarded-For` only when the proxy is trusted. Run
uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy address>` (the provided `compose.yaml` does
this). Otherwise every visitor shares the proxy's IP for rate limiting.

## Authorization

Every query is scoped by event. Objects of another event answer 404, never 403, so their existence is not
revealed.

| Role (per event) | Can |
|---|---|
| Superadmin (platform) | everything, including users and events |
| Organizer | manage the event, passports, projects, criteria, schools, bus calls, raffles, notices, members, results and exports |
| Attendant | deliver passports (next card, profile), look cards up, read schools and bus calls, read notices |
| Judge | submit jury evaluations (kept apart from the visitor ranking) |
| Team | read its own project's results and export them |
| Visitor | read its own progress, evaluate stands of its event, read notices for its audience |

- The ranking is visible to non-organizers only after the organization publishes it.
- Rules that affect results (goal, ranking thresholds) are frozen once the event closes.

## Integrity of results

- **Uniqueness.** At most one evaluation per (passport, project) and one per (judge, project), enforced by
  unique constraints.
- **Locking.** The event row is locked `FOR SHARE` and the passport `FOR UPDATE`, re-read on lock
  (`populate_existing`). Closing an event therefore waits for in-flight evaluations, and a revoked or
  paused passport cannot slip through.
- **Idempotent retries.** The same scores answer 200 without a new row. Different scores answer 409.
- **Serialized awards.** Badge awards are permanent. Pioneer order is serialized per event with an
  advisory lock.
- **Exact eligibility.** Ranking eligibility uses exact arithmetic over PostgreSQL numeric sums.
- **Spreadsheet exports.** Cells starting with `= + - @`, tab or CR are prefixed with `'` (formula
  injection).

## Logging and audit

- **Format.** Logs are JSON, one line per request: method, path, status, duration and request ID.
  Passport (`MD-…`) and team (`EQ-…`) codes are redacted, as are fields named like secrets. Stand tokens
  can appear in paths; they are public.
- **Audit trail.** Sensitive actions are recorded in the database: logins, user changes, status
  transitions, passport delivery and revocation, token rotation, raffles and publication. The audit code
  refuses to store passwords, tokens, codes or scores.
- **Retention.** `python -m app.cli purge --audit-retention-days 365` deletes audit entries older than the
  retention period, plus expired sessions and stale rate-limit counters. Schedule it daily.

## Production checklist

The application refuses to start in production when:
- `MD_COOKIE_SECURE` is not true;
- `MD_ALLOWED_HOSTS` contains `*`;
- the database URL uses the sample password;
- `MD_PUBLIC_BASE_URL` is not `https://`.

Operators also need to:

- Serve over HTTPS through a reverse proxy. Keep the database on a private network; never publish port
  5432.
- Create the first administrator with `create-admin --password-stdin`. No default account exists.
- Keep `seed-demo` away from production; it refuses to run there.
- Take daily `pg_dump` backups, store them encrypted off the server, and rehearse a restore (see
  [operations.md](operations.md)).
- Rotate stand QR codes or team codes from the admin area if a poster or link leaks.

## Review performed for v1.0 (2026-12-14)

| Check | Result |
|---|---|
| Object-level authorization, cross-event isolation | covered by tests (`test_events`, `test_passports`, `test_evaluations`, `test_reports`) |
| CSRF / origin / host | tests in `test_auth.py`, `test_foundation.py` |
| SQL injection | queries are SQLAlchemy expressions; two raw SQLite reads (importer, demo seed) use fixed table names |
| XSS | no raw HTML sinks in the frontend; CSP blocks inline script |
| Path traversal (SPA files) | `test_spa.py` |
| Formula injection in exports | `test_reports.py` |
| Secrets in repository | none; configuration comes from environment variables (`.env.example` has placeholders) |
| Dependencies | `npm audit`: 0 vulnerabilities. `pip-audit`: 0 in runtime dependencies; dev-only pytest 8.3.4 (PYSEC-2026-1845) upgraded to 9.0.3 |
| Load-related availability | activation lockout behind shared IPs and a pool deadlock found and fixed (see [performance.md](performance.md)) |
