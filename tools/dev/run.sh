#!/usr/bin/env bash
# Runs the whole platform on this machine: database, API and app on one address.
# Ctrl+C stops the API and the web server. The database keeps running (tools/dev/db.sh stop).
#   tools/dev/run.sh            http://localhost:8080
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
port="${ARCHIVAH_PORT:-8080}"
api="${ARCHIVAH_API_PORT:-8001}"
export ARCHIVAH_ORIGINS="${ARCHIVAH_ORIGINS:-http://localhost:$port}"
export ARCHIVAH_SITE="${ARCHIVAH_SITE:-http://localhost:$port}"
export ARCHIVAH_API="127.0.0.1:$api" ARCHIVAH_WEB="$root/web/out"

[ -f "$root/web/out/sw.js" ] || { echo "Build the app first: cd web && npm run build" >&2; exit 1; }
"$root/tools/dev/db.sh" start
cd "$root/server"
uv run python manage.py migrate -v 0
uv run gunicorn config.wsgi --bind "127.0.0.1:$api" --workers 2 --threads 4 --log-level warning &
trap 'kill $(jobs -p) 2>/dev/null; wait' EXIT INT TERM
caddy run --config "$root/deploy/Caddyfile" --adapter caddyfile 2>/dev/null &
echo "أرشيفه: $ARCHIVAH_SITE"
wait -n 2>/dev/null || wait
