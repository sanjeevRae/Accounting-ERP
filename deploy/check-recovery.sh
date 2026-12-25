#!/usr/bin/env bash
# Verify a recent encrypted snapshot on a throwaway database.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
: "${RESTIC_REPOSITORY:?Configure an encrypted backup repository}"
mkdir -p backups
exec 9>backups/.drill.lock
flock -n 9 || { echo "Recovery drill already running." >&2; exit 1; }
stage=$(mktemp -d "$PWD/backups/recovery-XXXXXXXX")
trap 'python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1])" "$stage"' EXIT
if [[ $# == 0 ]]; then
    host=${KHATA_BACKUP_HOST:-$(hostname)}
    restic snapshots --host "$host" --tag khata --group-by host --latest 1 --json > "$stage/list.json"
    snapshot=$(python3 - "$stage/list.json" <<'PY'
import json,sys
from datetime import datetime,timezone
from pathlib import Path
groups=json.loads(Path(sys.argv[1]).read_text())
records=[record for group in (groups or []) for record in group.get("snapshots",[group])]
if len(records)!=1:
    sys.exit("Expected one latest Khata snapshot for this backup host.")
record=records[0]
age=(datetime.now(timezone.utc)-datetime.fromisoformat(record["time"].replace("Z","+00:00"))).total_seconds()
if not -300<=age<=36*3600:
    sys.exit("Latest snapshot is stale or has a future timestamp.")
print(record["id"])
PY
    )
elif [[ $# == 1 ]]; then
    snapshot=$1
else
    exit 2
fi
[[ "$snapshot" =~ ^[0-9a-f]{64}$ ]] || { echo "Use a complete restic snapshot ID." >&2; exit 2; }
restic restore "$snapshot" --target "$stage/files" --verify
mapfile -d '' archives < <(find "$stage/files" -type f -name 'khata-*.dump' -print0)
[[ ${#archives[@]} == 1 ]] || { echo "Expected one PostgreSQL dump." >&2; exit 1; }
archive=${archives[0]}
[[ -s "$archive.events" && ! -L "$archive.events" ]] || { echo "Missing paired event archive." >&2; exit 1; }
bash deploy/restore-drill.sh "$archive" "$archive.events"
printf 'Recovery drill passed for snapshot %s\n' "$snapshot"
