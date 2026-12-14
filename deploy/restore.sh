#!/usr/bin/env sh
# Restores a dump made by backup.sh, REPLACING the current database.
#   deploy/restore.sh backups/mostra-YYYYMMDD-HHMMSS.dump --yes
set -eu
COMPOSE=${COMPOSE:-docker compose}
FILE=${1:?usage: restore.sh <dump> --yes}
[ "${2:-}" = "--yes" ] || { echo "This replaces the current database. Re-run with --yes to confirm." >&2; exit 2; }
[ -s "$FILE" ] || { echo "dump not found or empty: $FILE" >&2; exit 1; }
$COMPOSE exec -T db pg_restore --list < "$FILE" > /dev/null
$COMPOSE stop app
$COMPOSE exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --if-exists "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
$COMPOSE exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error' < "$FILE"
$COMPOSE start app
echo "restored $FILE"
