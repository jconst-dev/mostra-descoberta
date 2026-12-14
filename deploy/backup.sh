#!/usr/bin/env sh
# Logical backup of the compose database (custom format, compressed).
#   deploy/backup.sh [target_dir]        (default ./backups; keeps KEEP_DAYS days, default 14)
# Extra compose options (e.g. --env-file) can be passed with COMPOSE="docker compose --env-file ...".
set -eu
COMPOSE=${COMPOSE:-docker compose}
DIR=${1:-backups}
KEEP_DAYS=${KEEP_DAYS:-14}
mkdir -p "$DIR"
FILE="$DIR/mostra-$(date -u +%Y%m%d-%H%M%S).dump"
$COMPOSE exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner' > "$FILE.partial"
mv "$FILE.partial" "$FILE"
# A dump that cannot be listed is not a backup.
$COMPOSE exec -T db pg_restore --list < "$FILE" > /dev/null
find "$DIR" -name 'mostra-*.dump' -type f -mtime +"$KEEP_DAYS" -delete
echo "$FILE"
