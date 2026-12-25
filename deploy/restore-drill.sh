#!/usr/bin/env bash
# Restore a trusted archive into an isolated, disposable Compose project.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
archive=${1:?Supply the absolute path of a trusted dump}
[[ -s "$archive" && "$archive" = /* ]] || exit 2
project="khata-drill-$(python3 -c 'import secrets; print(secrets.token_hex(12))')"
drill() { KHATA_MAIL_ENABLED=0 docker compose -p "$project" -f compose.yaml "$@"; }
trap 'drill down --volumes' EXIT
if [[ -n "${2:-}" ]]; then [[ -s "$2" && "$2" = /* ]] || exit 2; fi
drill up --wait --wait-timeout 120 -d db
drill exec -T db pg_restore -U khata -d khata --single-transaction --exit-on-error --no-owner --no-privileges < "$archive"
drill run --rm --no-deps -T web python manage.py migrate --noinput
drill run --rm --no-deps -T web python manage.py verify_books
if [[ -n "${2:-}" ]]; then
    drill run --rm --no-deps -T web python manage.py audit_archive --check < "$2"
fi
echo "Isolated restore and reconciliation completed."
