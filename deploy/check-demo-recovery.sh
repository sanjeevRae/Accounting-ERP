#!/usr/bin/env bash
# Exercise the local SQLite backup path with synthetic books in a disposable directory.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
mkdir "$scratch/source" "$scratch/restored"
for target in source restored; do
  cp -R books khata static templates manage.py "$scratch/$target/"
done
export KHATA_DEMO=1 KHATA_PRODUCTION=0 KHATA_POSTGRES=0 KHATA_MAIL_ENABLED=0
unset KHATA_SECRET_KEY
cd "$scratch/source"
python manage.py migrate --noinput --verbosity 0
python manage.py seed_demo
python manage.py verify_books > "$scratch/before.txt"
grep -E '[1-9][0-9]* documents reconciled' "$scratch/before.txt"
python manage.py audit_archive > "$scratch/events.jsonl"
python manage.py dumpdata books > "$scratch/before.json"
snapshot=$(python manage.py backup_books)
cp "$snapshot" "$scratch/restored/demo.sqlite3"
cp .local-key "$scratch/restored/"
cd "$scratch/restored"
python manage.py migrate --check
python manage.py verify_books > "$scratch/after.txt"
python manage.py audit_archive --check < "$scratch/events.jsonl"
python manage.py dumpdata books > "$scratch/after.json"
cmp "$scratch/before.txt" "$scratch/after.txt"
cmp "$scratch/before.json" "$scratch/after.json"
echo "Restored demo records and reconciliations match."
