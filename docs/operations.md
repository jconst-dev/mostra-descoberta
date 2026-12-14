# Operations

## Install (Docker Compose)

Requirements: a Linux host with Docker Engine and the Compose plugin. For HTTPS, a domain pointing to
the host with ports 80/443 open.

```bash
git clone https://github.com/itsuki-ALMA/mostra-descoberta.git
cd mostra-descoberta
cp .env.example .env          # set POSTGRES_PASSWORD, MD_PUBLIC_BASE_URL, MD_ALLOWED_HOSTS, MD_DOMAIN
docker compose build
docker compose up -d db
docker compose run --rm app alembic upgrade head
docker compose run --rm app python -m app.cli create-admin --email you@example.org --name "Your Name"   # asks for the password
docker compose up -d app                      # http://127.0.0.1:8000 on the host
docker compose --profile https up -d          # optional: Caddy with automatic HTTPS for MD_DOMAIN
```

- **Private database.** The database is on an internal network and publishes no port.
- **Image.** The app container runs as an unprivileged user with a read-only root filesystem and
  answers `/api/v1/health` (liveness) and `/api/v1/ready` (database).
- **Your own proxy.** With an existing proxy (nginx, Traefik…), point it at `127.0.0.1:8000`. Disable
  response buffering for `/api/v1/events/*/stream` (SSE), and keep `MD_FORWARDED_ALLOW_IPS` restricted
  to the proxy.

### Local network trial (no domain)

Phones must reach the server, and the camera requires HTTPS. On a LAN, visitors can still type the code
or open the link printed on the card. In `.env`:

```
MD_ENVIRONMENT=development
MD_COOKIE_SECURE=false
MD_PUBLIC_BASE_URL=http://<server LAN IP>:8000
MD_ALLOWED_HOSTS=<server LAN IP>,localhost,127.0.0.1
MD_BIND=0.0.0.0
MD_FORWARDED_ALLOW_IPS=127.0.0.1
```

## Importing data from the original system

```bash
docker compose run --rm -v /path/to/mostra.db:/import/mostra.db:ro app \
  python -m app.cli import-legacy /import/mostra.db --slug mostra-2026 --name "Mostra 2026" --dry-run
```

- **Dry run first.** `--dry-run` imports, reconciles and rolls everything back, then prints counts,
  warnings and mismatches. If `mismatches` is empty, run again without `--dry-run`.
- **Original file.** It is opened read-only. `--backup-dir` writes a verified copy first.
- **What changes.**
  - The old admin PIN is not imported: create users instead.
  - Old 5-character stand tokens keep working; rotating them and reprinting the posters is recommended.

## Routine

| Task | Command / where |
|---|---|
| Logs (JSON, one line per request) | `docker compose logs -f app` |
| Health | `curl -fs http://127.0.0.1:8000/api/v1/ready` |
| Retention (daily) | `docker compose run --rm app python -m app.cli purge --audit-retention-days 365` |
| Backup (daily) | `deploy/backup.sh /secure/backups` (keeps 14 days; `KEEP_DAYS=30` to change) |
| Restore | `deploy/restore.sh /secure/backups/mostra-….dump --yes` |
| Stop | `docker compose down` (data stays in the `db-data` volume) |

Example cron (as a user allowed to run Docker):

```
15 3 * * * cd /srv/mostra-descoberta && deploy/backup.sh /srv/backups >> /var/log/mostra-backup.log 2>&1
30 3 * * * cd /srv/mostra-descoberta && docker compose run --rm app python -m app.cli purge >> /var/log/mostra-purge.log 2>&1
```

- **Backups.**
  - `backup.sh` writes a compressed custom-format `pg_dump` and verifies that it can be listed before
    keeping it.
  - Copy backups off the server, encrypted (they contain staff e-mails and event results).
  - A restore was rehearsed for v1.0: create data, back up, delete, restore with `--yes`, verify the data
    and sessions, and see the app healthy again.
- **Restore.** `restore.sh` stops the app, replaces the database, and starts the app again. Without
  `--yes` it refuses.

## Update and rollback

1. Back up: `deploy/backup.sh`.
2. Get the new version: `git fetch && git checkout <tag>`.
3. Build: `docker compose build app`.
4. Migrate: `docker compose run --rm app alembic upgrade head`.
5. Start: `docker compose up -d app`, then check `/api/v1/ready`.

Rollback:
- If the new version fails before step 4, check out the previous tag, build, and start it.
- If it fails after the migration:
  - restore the backup taken in step 1 (`deploy/restore.sh … --yes`);
  - then run the previous tag.
  - Alembic downgrades exist, but restoring the pre-update backup is the safer path during an event.

## Capacity and tuning

- **Workers.** `MD_WORKERS` processes, each with `MD_DB_POOL_SIZE` + `MD_DB_MAX_OVERFLOW` connections
  plus 6 auxiliary connections. Keep the total below PostgreSQL `max_connections` (100 by default).
- **Measured throughput** is in [performance.md](performance.md). Two workers comfortably serve a school
  science fair. Add workers (and CPU) for larger events.
- **Cost.** The stack needs no paid service. Hosting it on a VPS or cloud provider has costs set by that
  provider, which this project does not cover or promise.

## Troubleshooting

| Symptom | Check |
|---|---|
| App exits at start with a `MD_…` error | production guards: secure cookies, explicit hosts, real DB password, https public URL |
| `400 Invalid host header` | add the host name to `MD_ALLOWED_HOSTS` |
| `403 bad_origin` on actions | the site is opened under a host not in `MD_ALLOWED_HOSTS` |
| QR codes open the wrong address | `MD_PUBLIC_BASE_URL`; reprint cards/posters after changing it |
| Camera does not open | the page must be HTTPS (or `localhost`); visitors can type the code |
| Everyone hits "Muitas tentativas" | the proxy IP is used for rate limiting: set `MD_FORWARDED_ALLOW_IPS` to the proxy |
| Realtime updates arrive late behind a proxy | disable response buffering for SSE |
