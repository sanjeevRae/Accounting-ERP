#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mkdir -p backups
events=$(mktemp backups/events-XXXXXXXX.partial)
docker compose run --rm --no-deps -T web python manage.py audit_archive > "$events"
docker compose run --rm --no-deps -T web python manage.py audit_archive --check < "$events"
partial=$(mktemp backups/khata-XXXXXXXX.partial)
docker compose exec -T db pg_dump -U khata -d khata -Fc --no-owner > "$partial"
docker compose exec -T db pg_restore --list < "$partial" >/dev/null
snapshot="backups/khata-$(date -u +%Y%m%dT%H%M%SZ)-$(basename "$partial" .partial).dump"
mv -n "$partial" "$snapshot"
mv -n "$events" "$snapshot.events"
echo "Verified archive directory for $snapshot"
if [[ -n "${RESTIC_REPOSITORY:-}" ]]; then
    restic backup --tag khata "$snapshot" "$snapshot.events"
    restic check --read-data-subset=1%
else
    echo "Only a local backup exists. Configure restic for off-host storage." >&2
fi
