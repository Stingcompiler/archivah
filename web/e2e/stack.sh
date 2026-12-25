#!/usr/bin/env bash
# The real stack for the browser tests, on its own database and ports.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
export ARCHIVAH_DB_NAME=archivah_e2e ARCHIVAH_PORT=8090 ARCHIVAH_API_PORT=8091 ARCHIVAH_MEDIA="$root/.local/e2e-media"
"$root/tools/dev/db.sh" start
psql -h 127.0.0.1 -p "${ARCHIVAH_DB_PORT:-54330}" -U postgres -tAc "select 1 from pg_database where datname='archivah_e2e'" \
  | grep -q 1 || psql -h 127.0.0.1 -p "${ARCHIVAH_DB_PORT:-54330}" -U postgres -qc "create database archivah_e2e owner archivah"
(cd "$root/server" && uv run python manage.py migrate -v 0 && DJANGO_SETTINGS_MODULE=config.settings uv run python -m tests.e2e_seed)
exec "$root/tools/dev/run.sh"
