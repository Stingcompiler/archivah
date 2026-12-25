#!/usr/bin/env bash
# A private PostgreSQL for this project, on its own port and data folder.
# It never touches other databases on this machine.
#   tools/dev/db.sh start | stop | status
set -euo pipefail
export LC_ALL=C  # macOS: PostgreSQL refuses to start without a valid locale
root="$(cd "$(dirname "$0")/../.." && pwd)"
data="$root/.local/pg"
port="${ARCHIVAH_DB_PORT:-54330}"

case "${1:-start}" in
  start)
    if [ ! -s "$data/PG_VERSION" ]; then
      mkdir -p "$data"
      # Local connections only, development data only: no password.
      initdb -D "$data" -U postgres -A trust -E UTF8 --locale=C >/dev/null
    fi
    pg_ctl -D "$data" status >/dev/null || pg_ctl -D "$data" -w -l "$root/.local/pg.log" \
      -o "-p $port -c listen_addresses=127.0.0.1 -c unix_socket_directories=''" start >/dev/null
    q() { psql -h 127.0.0.1 -p "$port" -U postgres -d postgres -tAc "$1"; }
    [ "$(q "select 1 from pg_roles where rolname='archivah'")" = 1 ] || q "create role archivah login createdb" >/dev/null
    [ "$(q "select 1 from pg_database where datname='archivah'")" = 1 ] || q "create database archivah owner archivah" >/dev/null
    echo "PostgreSQL ready on 127.0.0.1:$port" ;;
  stop) pg_ctl -D "$data" -m fast stop ;;
  status) pg_ctl -D "$data" status ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
