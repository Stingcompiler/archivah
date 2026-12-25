#!/usr/bin/env bash
# The real stack for the browser tests, on its own database and ports.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
slot="${E2E_SLOT:-0}"
export ARCHIVAH_DB_NAME="archivah_e2e$([ "$slot" = 0 ] || echo "_$slot")"
export ARCHIVAH_PORT=$((8090 + slot * 10)) ARCHIVAH_API_PORT=$((8091 + slot * 10))
export ARCHIVAH_QUEUE_PORT=$((63791 + slot))
export ARCHIVAH_MEDIA="$root/.local/e2e-media-$slot"
"$root/tools/dev/db.sh" start
q() { psql -h 127.0.0.1 -p "${ARCHIVAH_DB_PORT:-54330}" -U postgres -tAqc "$1"; }
[ "$(q "select 1 from pg_database where datname='$ARCHIVAH_DB_NAME'")" = 1 ] || q "create database $ARCHIVAH_DB_NAME owner archivah"
(cd "$root/server" && uv run python manage.py migrate -v 0 && DJANGO_SETTINGS_MODULE=config.settings uv run python -m tests.e2e_seed)
trap 'kill $(jobs -p) 2>/dev/null; wait' EXIT INT TERM
if [ "${ARCHIVAH_OCR:-}" != 1 ]; then
  (cd "$root/server" && exec uv run python "$root/web/e2e/reader.py" $((ARCHIVAH_API_PORT + 5))) &
  export ARCHIVAH_OCR_URL="http://127.0.0.1:$((ARCHIVAH_API_PORT + 5))"
fi
"$root/tools/dev/run.sh" &
wait
