#!/usr/bin/env bash
# Brings a backup back. It never writes over anything: the database must be new or empty, and so must the folder.
#   restore.sh to <database> <folder> [backup id]    then point ARCHIVAH_DB_NAME and ARCHIVAH_MEDIA at them
#   restore.sh drill [backup id]                     the same into a temporary place, checked and removed
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

sql() { psql --no-psqlrc -qtA -v ON_ERROR_STOP=1 "$@"; }

bring() { # database, folder, backup
  local db="$1" media="$2" started=$SECONDS
  snapshot "$3"
  echo "backup ${id:0:8} of $taken_at"
  restic dump "$id" "$dump_path" >"$work/$DUMP"
  # In one transaction: all of it or nothing.
  pg_restore --dbname="$db" --no-owner --no-privileges --no-comments --single-transaction --exit-on-error "$work/$DUMP"
  restic restore "$id:$media_path" --target "$media"
  (
    cd "$root/server"
    export ARCHIVAH_DB_NAME="$db" ARCHIVAH_MEDIA="$media"
    uv run python manage.py migrate -v 0 # the code may be newer than the backup
    uv run python manage.py after_restore --taken-at "$taken_at"
  ) || die "everything was brought back, but it is not right: read the last line above before using it"
  echo "restored and checked in $((SECONDS - started)) seconds"
}

to() {
  local db="$1" media="$2"
  [[ "$db" =~ ^[a-z_][a-z0-9_]*$ ]] || die "a database name has small letters, digits and _ only"
  [ -z "$(ls -A "$media" 2>/dev/null)" ] || die "$media is not empty. Nothing was changed"
  if [ "$(sql -d postgres -c "select 1 from pg_database where datname = '$db'")" = 1 ]; then
    [ "$(sql -d "$db" -c "select count(*) from pg_tables where schemaname = 'public'")" = 0 ] ||
      die "the database $db is not empty. Nothing was changed"
  else
    createdb "$db"
  fi
  mkdir -p "$media"
  media="$(cd "$media" && pwd -P)"
  bring "$db" "$media" "$3"
  cat <<END

Before opening the service:
  1. Set ARCHIVAH_DB_NAME=$db and ARCHIVAH_MEDIA=$media, then start it.
  2. Everyone signs in again. Phones send back the claims and notes that only they still have.
  3. What was done after $taken_at is gone: decisions on payments, statements, documents,
     and people or devices that were stopped. Stop those again first.
END
}

drill() {
  local media="$work/media"
  temporary="archivah_drill_$$"
  createdb "$temporary"
  trap 'code=$?; dropdb --if-exists --force "${temporary:?}" || true; finish drill "$code"' EXIT # only what this run made
  mkdir -p "$media"
  bring "$temporary" "$media" "$1"
  echo "drill passed"
}

usage() { echo "usage: $0 to <database> <folder> [backup id] | drill [backup id]" >&2; exit 2; }
command -v uv >/dev/null || die "uv is not installed"
case "${1:-}" in
  to) [ $# -ge 3 ] && [ $# -le 4 ] || usage ;;
  drill) [ $# -le 2 ] || usage ;;
  *) usage ;;
esac
workspace
trap clean EXIT
trap 'exit 130' INT TERM
if [ "$1" = to ]; then to "$2" "$3" "${4:-latest}"; else drill "${2:-latest}"; fi
