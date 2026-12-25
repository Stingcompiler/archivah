#!/usr/bin/env bash
# One encrypted backup: the database and the files together, in a restic repository outside this server.
#   backup.sh init      once: makes the repository
#   backup.sh           makes a backup, checks the repository, removes what is past its time
#   backup.sh status    says how old the last one is, and fails when it is older than 26 hours
#   backup.sh list
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

run() {
  trap 'finish backup $?' EXIT
  trap 'exit 130' INT TERM
  # A copy on the same disk is lost with the disk. A mounted external disk is a choice someone makes.
  if [ "${ARCHIVAH_ENV:-}" = production ] && [[ ! "$RESTIC_REPOSITORY" =~ ^[a-z0-9]+: ]] && [ "${ARCHIVAH_BACKUP_LOCAL:-}" != 1 ]; then
    die "$RESTIC_REPOSITORY is on this machine. Use another place, or set ARCHIVAH_BACKUP_LOCAL=1 for an external disk"
  fi
  # An empty folder is right on a new server. With files in the database it is a disk that is not mounted.
  if [ -z "$(ls -A "$ARCHIVAH_MEDIA" 2>/dev/null)" ]; then
    [ "$(psql -XqtA -d "$ARCHIVAH_DB_NAME" -c "select count(*) from core_fileobject")" = 0 ] ||
      die "ARCHIVAH_MEDIA has no files and the database names some: $ARCHIVAH_MEDIA"
    mkdir -p "$ARCHIVAH_MEDIA"
  fi
  restic unlock # only locks whose process is gone
  workspace

  # The database first. A file is written before the row that names it, so every row in the dump has its file.
  # Not compressed here: restic compresses, and stores only what changed since yesterday.
  pg_dump --format=custom --compress=0 --file="$work/$DUMP" "$ARCHIVAH_DB_NAME"
  pg_restore --list "$work/$DUMP" >/dev/null

  # Exit 3 means a file vanished while it was read, as when a person deletes a document. Once more, then it is a failure.
  store() { restic backup --tag "$TAG" --group-by host,tags "$work/$DUMP" "$(cd "$ARCHIVAH_MEDIA" && pwd -P)"; }
  local code=0
  store || code=$?
  if [ "$code" = 3 ]; then code=0; store || code=$?; fi
  [ "$code" = 0 ] || die "restic failed ($code). This backup is not complete"

  # Individuals were promised that what they delete is gone: old backups end too.
  restic forget --prune --tag "$TAG" --group-by tags \
    --keep-within 2d --keep-daily "${ARCHIVAH_BACKUP_DAYS:-14}" --keep-weekly "${ARCHIVAH_BACKUP_WEEKS:-4}"
  # The structure every time, and one part in fourteen of the data itself: all of it every two weeks.
  restic check --read-data-subset="$((10#$(date +%j) % 14 + 1))/14"
  snapshot latest
  echo "backup ${id:0:8} made at $taken_at"
}

status() {
  snapshot latest
  python3 - "$id" "$taken_at" <<'PY'
import re, sys
from datetime import datetime, timezone
taken = datetime.fromisoformat(re.sub(r"\.\d+", "", sys.argv[2]).replace("Z", "+00:00"))
hours = (datetime.now(timezone.utc) - taken).total_seconds() / 3600
print(f"last backup {sys.argv[1][:8]}: {hours:.1f} hours ago")
sys.exit(hours > 26)
PY
}

case "${1:-run}" in
  init) command restic init ;;
  run) run ;;
  status) status ;;
  list) command restic snapshots --tag "$TAG" ;;
  *) echo "usage: $0 [init|run|status|list]" >&2; exit 2 ;;
esac
