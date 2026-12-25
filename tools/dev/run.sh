#!/usr/bin/env bash
# Runs the whole platform on this machine: database, queue, workers, API and app on one address.
# Ctrl+C stops all of it but the database, which keeps running (tools/dev/db.sh stop).
#   tools/dev/run.sh                  http://localhost:8080
#   ARCHIVAH_OCR=1 tools/dev/run.sh   with the local reading engine (llama-server and samples/models)
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
port="${ARCHIVAH_PORT:-8080}"
api="${ARCHIVAH_API_PORT:-8001}"
export ARCHIVAH_ORIGINS="${ARCHIVAH_ORIGINS:-http://localhost:$port}"
export ARCHIVAH_SITE="${ARCHIVAH_SITE:-http://localhost:$port}"
queue="${ARCHIVAH_QUEUE_PORT:-63790}"
export ARCHIVAH_API="127.0.0.1:$api" ARCHIVAH_WEB="$root/web/out"

[ -f "$root/web/out/sw.js" ] || { echo "Build the app first: cd web && npm run build" >&2; exit 1; }
"$root/tools/dev/db.sh" start
cd "$root/server"
uv run python manage.py migrate -v 0
trap 'kill $(jobs -p) 2>/dev/null; wait' EXIT INT TERM

redis="$(command -v redis-server || ls /opt/homebrew/opt/redis/bin/redis-server 2>/dev/null || true)"
if [ -n "$redis" ]; then
  "$redis" --port "$queue" --bind 127.0.0.1 --save "" --appendonly no --loglevel warning >/dev/null &
  export ARCHIVAH_REDIS_URL="redis://127.0.0.1:$queue/0"
fi
if [ "${ARCHIVAH_OCR:-}" = 1 ]; then
  models="$root/samples/models"
  llama-server -m "$models/nuqta-ocr-0.8b-Q8_0.gguf" --mmproj "$models/nuqta-ocr-0.8b-mmproj-f16.gguf" \
    --host 127.0.0.1 --port "$((api + 5))" --temp 0 -np 1 --load-mode none --cache-ram 0 -c 12288 \
    --image-max-tokens 4096 --jinja >/dev/null 2>&1 &
  export ARCHIVAH_OCR_URL="http://127.0.0.1:$((api + 5))"
fi
if [ -n "$redis" ]; then
  uv run celery -A config worker -B -s "$root/.local/beat-$api" --pool threads --concurrency 3 \
    -Q default,webhooks,reading --loglevel warning &
else
  uv run python manage.py run_jobs --watch &  # no queue here: one process looks at the table
fi
uv run gunicorn config.wsgi --bind "127.0.0.1:$api" --workers 2 --threads 4 --log-level warning &
caddy run --config "$root/deploy/Caddyfile" --adapter caddyfile 2>/dev/null &
echo "أرشيفه: $ARCHIVAH_SITE"
wait -n 2>/dev/null || wait
