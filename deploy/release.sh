#!/usr/bin/env bash
# On the server, as root. Called by ship.sh from inside a release, or by hand.
#   release.sh up                 builds this release, updates the database, starts it, and goes back if it is not well
#   release.sh site <domain>      once: adds the domain to the server's Caddy, beside the other sites
#   release.sh manage <command…>  a manage.py command in the running app
#   release.sh reading on | off   reading photos. The engine's two files must be in /opt/archivah/models
#   release.sh start | stop | status
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)" # the release this script is in
home=/opt/archivah data=/srv/archivah/data settings=/etc/archivah.env
die() { echo "release: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "run it with sudo"

compose() { # release folder, then what to do. The settings are read here, and never shown
  local folder; folder="$(readlink -f "$1")"; shift # its own name, not "current"
  (
    set -a; . "$settings"; set +a
    ARCHIVAH_RELEASE="$(basename "$folder")" docker compose -f "$folder/deploy/compose.yml" --progress quiet "$@"
  )
}
well() { # the whole path but the server's Caddy: page, app, database
  local host port="${ARCHIVAH_LOCAL_PORT:-8700}"
  host="$(. "$settings"; echo "${ARCHIVAH_HOSTS%%,*}")"
  for _ in $(seq 30); do
    if curl -fsS -m 5 -H "Host: $host" -H "X-Forwarded-Proto: https" "http://127.0.0.1:$port/api/v1/health" 2>/dev/null | grep -q true &&
      curl -fsS -m 5 -o /dev/null -H "Host: $host" "http://127.0.0.1:$port/login/"; then return 0; fi
    sleep 2
  done
  return 1
}
ready() {
  if [ -e /srv/archivah/vault.img ] && ! mountpoint -q "$data"; then
    die "the encrypted folder is closed. Open it first: sudo $here/deploy/vault.sh open"
  fi
}
first_time() {
  if [ ! -e "$settings" ]; then
    [ -n "${ARCHIVAH_DOMAIN:-}" ] || die "the first time needs ARCHIVAH_DOMAIN=<domain>"
    [ ! -e "$data/db/PG_VERSION" ] || die "there is a database in $data, and no $settings to open it with"
    (
      umask 077
      cat >"$settings.new" <<END
# Made on this server by release.sh. Keep a copy of ARCHIVAH_SECRET_KEY outside it (tools/backup/README.md).
ARCHIVAH_ENV=production
ARCHIVAH_SITE=https://$ARCHIVAH_DOMAIN
ARCHIVAH_HOSTS=$ARCHIVAH_DOMAIN
ARCHIVAH_ORIGINS=https://$ARCHIVAH_DOMAIN
ARCHIVAH_SECRET_KEY=$(openssl rand -hex 48)
ARCHIVAH_DB_NAME=archivah
ARCHIVAH_DB_USER=archivah
ARCHIVAH_DB_PASSWORD=$(openssl rand -hex 24)
ARCHIVAH_DB_ROOT_PASSWORD=$(openssl rand -hex 24)
END
      mv "$settings.new" "$settings"
    )
  fi
  ready
  install -d -m 711 /srv/archivah
  [ -d "$data" ] || install -d -m 711 "$data"
  [ -d "$data/db" ] || install -d -m 700 "$data/db"
  for part in media state; do [ -d "$data/$part" ] || install -d -m 700 -o 10001 -g 10001 "$data/$part"; done
}

up() {
  local before="" old
  [ "$(df --output=avail -m /opt | tail -1)" -gt 4000 ] || die "less than 4 GB left on the disk"
  first_time
  [ ! -L "$home/current" ] || before="$(readlink -f "$home/current")"
  for target in server web; do
    nice -n 10 docker build --quiet --target "$target" -t "archivah-$target:$(basename "$here")" -f "$here/deploy/Dockerfile" "$here" >/dev/null
  done
  compose "$here" up -d --wait db queue
  compose "$here" run --rm --no-TTY app python manage.py migrate -v 0
  if compose "$here" up -d --remove-orphans --wait --wait-timeout 180 && well; then
    ln -sfn "$here" "$home/current"
    echo "running: $(basename "$here")"
  else
    compose "$here" logs --tail 30 app worker web >&2 || true
    # The database keeps the newer shape. Each migration must therefore leave the release before it working.
    if [ -n "$before" ] && [ "$before" != "$here" ]; then
      compose "$before" up -d --remove-orphans --wait --wait-timeout 180 || true
      well && die "this release is not well. The one before it is back: $(basename "$before")"
    fi
    die "this release is not well"
  fi
  # This release and the two before it stay, to go back to.
  for old in $(ls -1dt "$home"/releases/*/ | tail -n +4); do
    [ "$(readlink -f "$old")" != "$here" ] || continue
    docker image rm "archivah-server:$(basename "$old")" "archivah-web:$(basename "$old")" >/dev/null 2>&1 || true
    rm -rf "${old:?}"
  done
  [ -e /srv/archivah/vault.img ] || echo "NOT ENCRYPTED: no real data before deploy/vault.sh create"
}

site() {
  local domain="${1:-}" file=/etc/caddy/sites.d/archivah.caddy
  [[ "$domain" =~ ^[a-z0-9.-]+$ ]] || die "usage: release.sh site <domain>"
  [ -d /etc/caddy/sites.d ] || die "this server's Caddy has no sites.d"
  [ ! -e "$file" ] || die "$file is already there"
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || die "the server's Caddy file was not valid before this. Nothing was changed"
  printf '# Archivah\n%s {\n\treverse_proxy 127.0.0.1:%s\n}\n' "$domain" "${ARCHIVAH_LOCAL_PORT:-8700}" >"$file"
  if ! caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
    rm -f "$file"
    die "Caddy does not accept it. The file was taken away, and the other sites were not touched"
  fi
  systemctl reload caddy
  echo "Caddy knows $domain now"
}

put_settings() { # its text comes in. Never half written, and only root reads it
  (umask 077; cat >"$settings.new") && mv "$settings.new" "$settings"
}
reading() { # on or off
  local before
  [ -L "$home/current" ] || die "nothing is running yet"
  ready
  if [ "$1" = on ]; then
    (cd "$home/models" && sha256sum --check --quiet "$here/deploy/models.sha256") || die "the engine's files are missing or damaged"
  fi
  before="$(cat "$settings")"
  {
    grep -vE '^(COMPOSE_PROFILES|ARCHIVAH_OCR_URL|ARCHIVAH_OCR_PIXELS)=' <<<"$before"
    [ "$1" = off ] || printf '%s\n' COMPOSE_PROFILES=reading ARCHIVAH_OCR_URL=http://ocr:8080 ARCHIVAH_OCR_PIXELS=1000000
  } | put_settings
  if compose "$home/current" up -d --wait --wait-timeout 180 && well; then
    [ "$1" = on ] || compose "$home/current" --profile reading stop ocr
    echo "reading: $1"
  else
    put_settings <<<"$before"
    compose "$home/current" --profile reading stop ocr || true
    compose "$home/current" up -d --wait --wait-timeout 180 || true
    die "it did not start. The settings from before are back"
  fi
}

case "${1:-}" in
  up) up ;;
  site) site "${2:-}" ;;
  manage) shift; compose "$home/current" exec app python manage.py "$@" ;;
  reading) case "${2:-}" in on | off) reading "$2" ;; *) die "usage: release.sh reading on | off" ;; esac ;;
  start) ready; compose "$home/current" up -d --wait --wait-timeout 180 && well || die "not well"; echo started ;;
  stop) compose "$home/current" stop ;;
  status) compose "$home/current" ps --all; well && echo well ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
