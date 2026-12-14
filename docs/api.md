# API

Base path `/api/v1`. In non-production environments, the interactive OpenAPI documentation is served at
`/api/docs` and the schema at `/api/openapi.json`.

## Conventions

- **Bodies.** JSON request and response bodies, at most 64 KiB.
- **Errors.** `{"error": {"code": "…", "message": "…", "request_id": "…", "details": …}}`. `code` is
  stable; `message` is user-facing Portuguese.
- **Authentication.** The session cookie `md_session`. Unsafe methods also need `X-CSRF-Token`, whose
  value is the `md_csrf` cookie, and a same-origin `Origin`/`Referer` when the browser sends one.
- **Scoping.** Everything under `/events/{event_id}` is scoped to that event. Other events' objects
  answer 404.

## Endpoints

| Area | Method and path | Who |
|---|---|---|
| Health | `GET /health`, `GET /ready` (database) | anyone |
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/password` | user |
| Users | `GET/POST /users`, `PATCH /users/{id}` (activate/deactivate) | superadmin |
| Events | `GET/POST /events`, `GET/PATCH /events/{id}`, `POST /events/{id}/status`, `POST /events/{id}/results-publication`, `POST /events/{id}/duplicate` | organizer (create: superadmin) |
| Members | `GET/POST /events/{id}/members`, `DELETE /events/{id}/members/{mid}` | organizer |
| Courses | `GET/POST /events/{id}/courses`, `PATCH/DELETE …/courses/{cid}` | organizer (read: event members) |
| Projects | `GET/POST /events/{id}/projects`, `GET/PATCH/DELETE …/projects/{pid}`, `POST …/stand-token`, `POST …/team-token`, `GET …/schemes` | organizer |
| Passports | `GET/POST /events/{id}/passports`, `POST …/passports/next`, `GET …/by-code/{code}`, `POST/DELETE …/{pid}/reservation`, `POST …/{pid}/delivery`, `PUT …/{pid}/profile`, `POST …/{pid}/revocation` | staff (issue/revoke: organizer) |
| Schools | `GET/POST /events/{id}/schools`, `PATCH/DELETE …/schools/{sid}`, `POST/DELETE …/schools/{sid}/classes[/{cid}]` | organizer (read: staff) |
| Bus calls | `GET/POST /events/{id}/alerts`, `POST …/alerts/{aid}/end` | organizer (read: staff) |
| Notices | `GET/POST /events/{id}/notifications`, `GET …/inbox`, `POST …/{nid}/read` | organizer; inbox: anyone in the event |
| Raffles | `GET/POST /events/{id}/raffles`, `POST/DELETE …/raffles/{did}/claim` | organizer |
| Results | `GET /events/{id}/ranking?course_id=&without_course=&kind=visitor\|judge`, `GET …/projects/{pid}/results`, `POST …/projects/{pid}/jury-evaluations` | organizer; ranking: members once published; jury: judge |
| Reports | `GET /events/{id}/reports/indicators`, `GET …/exports/{ranking\|evaluations\|projects\|passports}.{csv\|xlsx\|pdf}`, `GET …/print/passports.pdf?status=`, `GET …/print/posters.pdf` | organizer |
| Realtime | `GET /events/{id}/stream` (SSE; `Last-Event-ID` or `?after=`) | anyone in the event, filtered by audience |
| Visitor | `POST /visitor/session` `{code}`, `GET /visitor/me`, `GET /visitor/projects`, `GET /visitor/stands/{token}`, `POST /visitor/evaluations` `{stand_token, scores}` | visitor |
| Team | `POST /team/session` `{token}`, `GET /team/results`, `GET /team/export.csv` | team |

## Status codes worth handling

| Code | Meaning |
|---|---|
| 201 | evaluation recorded |
| 200 on `POST /visitor/evaluations` | identical retry (nothing new recorded) |
| 409 | conflict: already evaluated with different scores, invalid transition, event not open, … |
| 423 | evaluations paused by a bus call |
| 429 | too many attempts; `details.retry_after_seconds` |
| 413 | body too large |
