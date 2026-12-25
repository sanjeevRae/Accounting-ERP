#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mkdir -p backups
exec 9>backups/.backup.lock
flock -n 9 || { echo "Backup already running." >&2; exit 1; }
partial=
events=
cleanup() {
    if [[ -n "$events" && -f "$events" ]]; then unlink "$events"; fi
    if [[ -n "$partial" && -f "$partial" ]]; then unlink "$partial"; fi
}
trap cleanup EXIT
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
    if [[ "${KHATA_REQUIRE_OFFSITE:-0}" == 1 ]]; then
        case "$RESTIC_REPOSITORY" in
            s3:*|sftp:*|b2:*|azure:*|gs:*|swift:*|rest:https://*|rclone:*) ;;
            *) echo "A remote restic repository is required. Local dump retained." >&2; exit 1 ;;
        esac
    fi
    restic backup --tag khata --host "${KHATA_BACKUP_HOST:-$(hostname)}" "$snapshot" "$snapshot.events"
    restic check --read-data-subset=1%
else
    echo "Only a local backup exists. Configure restic for off-host storage." >&2
    if [[ "${KHATA_REQUIRE_OFFSITE:-0}" == 1 ]]; then exit 1; fi
fi
