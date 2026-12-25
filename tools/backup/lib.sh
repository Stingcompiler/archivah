# Shared by backup.sh and restore.sh. The same settings as the server, with the same development values.
umask 077 # everything written here is private
export LC_ALL=C
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

die() { echo "backup: $*" >&2; exit 1; }
need() { # name, development value
  [ -n "${!1:-}" ] && return
  [ "${ARCHIVAH_ENV:-development}" != production ] || die "$1 is required in production"
  export "$1=$2"
}
need ARCHIVAH_DB_NAME archivah
need ARCHIVAH_DB_USER archivah
need ARCHIVAH_DB_HOST 127.0.0.1
need ARCHIVAH_DB_PORT 54330
need ARCHIVAH_MEDIA "$root/server/media"
export PGHOST="$ARCHIVAH_DB_HOST" PGPORT="$ARCHIVAH_DB_PORT" PGUSER="$ARCHIVAH_DB_USER" PGPASSWORD="${ARCHIVAH_DB_PASSWORD:-}"

for tool in restic pg_dump pg_restore psql; do command -v "$tool" >/dev/null || die "$tool is not installed"; done
[ -n "${RESTIC_REPOSITORY:-}" ] || die "RESTIC_REPOSITORY says where the backups go (see tools/backup/README.md)"
[ -n "${RESTIC_PASSWORD_FILE:-}${RESTIC_PASSWORD:-}${RESTIC_PASSWORD_COMMAND:-}" ] || die "RESTIC_PASSWORD_FILE is required"

TAG=archivah
DUMP=archivah.dump
restic() { command restic --quiet --retry-lock 10m "$@"; }

# A place for the dump and for restored files, which are not encrypted. Emptied however the script ends.
workspace() {
  local home="${ARCHIVAH_BACKUP_WORK:-$root/.local/backup}" old
  mkdir -p "$home"
  work="$(mktemp -d "$home/work.XXXXXX")"
  for old in "${home:?}"/work.*; do # what a power cut left behind
    [ -z "$(find "$old" -maxdepth 0 -type d -mmin +1440)" ] || rm -rf "${old:?}"
  done
}
clean() { rm -rf "${work:?}"; }

# For server monitoring (manage.py watch), in the running database. finish <name> <exit code>: how this run ended, then clean up.
mark() { # name, ok_at or failed_at
  psql -XqtA -v ON_ERROR_STOP=1 -d "$ARCHIVAH_DB_NAME" >/dev/null -c "insert into core_pulse (name, $2) values ('$1', now())
    on conflict (name) do update set $2 = excluded.$2" || echo "backup: monitoring was not told" >&2
}
finish() {
  if [ "$2" = 0 ]; then mark "$1" ok_at; else mark "$1" failed_at; fi
  [ -z "${work:-}" ] || clean
  exit "$2"
}

# snapshot <id|latest>: sets id, taken_at, dump_path and media_path of one backup.
snapshot() {
  local all
  all="$(restic snapshots --json --tag "$TAG")" || die "cannot read the backups"
  IFS=$'\t' read -r id taken_at dump_path media_path < <(DUMP="$DUMP" WANTED="$1" python3 -c '
import json, os, re, sys
from datetime import datetime
wanted = os.environ["WANTED"]
found = [s for s in json.load(sys.stdin) or [] if wanted == "latest" or (len(wanted) >= 8 and s["id"].startswith(wanted))]
if found:
    # Not as text: a clock change or another server writes another zone.
    s = max(found, key=lambda s: datetime.fromisoformat(re.sub(r"\.\d+", "", s["time"]).replace("Z", "+00:00")))
    dump = [p for p in s["paths"] if p.endswith("/" + os.environ["DUMP"])]
    media = [p for p in s["paths"] if p not in dump]
    if len(dump) == len(media) == 1:
        print(s["id"], s["time"], dump[0], media[0], sep="\t")' <<<"$all") || die "no backup found for \"$1\""
}
