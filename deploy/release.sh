#!/usr/bin/env bash
# On the server, as root. Called by ship.sh from inside a release, or by hand.
#   release.sh up                 builds this release, updates the database, starts it, and goes back if it is not well
#   release.sh site <domain>      once: adds the domain to the server's Caddy, beside the other sites
#   release.sh manage <command…>  a manage.py command in the running app
#   release.sh reading on | off   reading photos. The engine's two files must be in /opt/archivah/models
#   release.sh alerts on | off    mail when something is wrong. It asks for the mail account, and tries it first
#   release.sh watch [--show]     one look at the server, as the timer does every five minutes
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

look() { # its own container: the app may be what is wrong
  install -d -m 700 -o 10001 -g 10001 /srv/archivah/watch
  compose "$home/current" run --rm --no-TTY watch python manage.py watch "$@"
}
ask() { # question, what is offered, what it must look like
  local answer
  while :; do
    read -rp "$1${2:+ [$2]}: " answer </dev/tty
    answer="${answer:-$2}"
    if [[ "$answer" =~ $3 ]]; then echo "$answer"; return; fi
    echo "That does not look right." >/dev/tty
  done
}
timer=/etc/systemd/system/archivah-watch
without_mail() { grep -vE '^ARCHIVAH_(ALERT_EMAILS|SMTP_[A-Z]+)=' "$settings"; }
alerts_on() {
  local mail='^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+$' from to server password="" offered=""
  [ -L "$home/current" ] || die "nothing is running yet"
  { : >/dev/tty; } 2>/dev/null || die "it asks questions: connect with ssh -t"
  echo "The account that sends the messages. What you type is kept in $settings, which only root reads."
  from="$(ask "Its address" "" "$mail")"
  case "${from##*@}" in gmail.com | googlemail.com) offered=smtp.gmail.com:587 ;; esac
  server="$(ask "Its mail server, with the port" "$offered" '^[A-Za-z0-9.-]+:[0-9]+$')"
  [ "$server" != smtp.gmail.com:587 ] || echo "Google wants an app password here, not your own: https://myaccount.google.com/apppasswords"
  while [ -z "$password" ]; do
    read -rsp "Its password (it is not shown): " password </dev/tty
    echo
    [ "${server%:*}" != smtp.gmail.com ] || password="${password// /}" # Google shows it in four parts
    # The settings are read by bash and by Docker, and these two characters mean something else to one of them.
    if [[ "$password" == *[\'\\]* ]]; then
      echo "It has a ' or a \\ in it, which the settings cannot hold. Use another password."
      password=""
    fi
  done
  to="$(ask "Who receives the messages" "$from" "$mail")"

  was="$(cat "$settings")" # not local: the trap reads it after this function is gone
  trap 'put_settings <<<"$was"; echo "release: nothing was kept. The settings are as before" >&2' EXIT
  { without_mail; printf "%s='%s'\n" ARCHIVAH_ALERT_EMAILS "$to" ARCHIVAH_SMTP_HOST "${server%:*}" ARCHIVAH_SMTP_PORT "${server##*:}" \
    ARCHIVAH_SMTP_USER "$from" ARCHIVAH_SMTP_PASSWORD "$password" ARCHIVAH_SMTP_FROM "$from"; } | put_settings
  echo "Sending a test message…"
  look --test || die "the message was not sent. The line above says why: look at the address, the mail server and the password"
  trap - EXIT
  cat >"$timer.service" <<END
[Unit]
Description=Archivah: is the server well?
After=docker.service

[Service]
Type=oneshot
ExecStart=$home/current/deploy/release.sh watch
TimeoutStartSec=150
Nice=10
END
  cat >"$timer.timer" <<END
[Unit]
Description=Archivah: a look every five minutes

[Timer]
OnBootSec=3min
OnUnitActiveSec=5min
AccuracySec=30s

[Install]
WantedBy=timers.target
END
  systemctl daemon-reload
  systemctl enable --quiet "$(basename "$timer").timer"
  systemctl restart "$(basename "$timer").timer"
  systemctl start --no-block "$(basename "$timer").service"
  echo "alerts: on. A test message went to $to, and the server is looked at every five minutes"
}
alerts_off() {
  if [ -e "$timer.timer" ]; then
    systemctl disable --quiet --now "$(basename "$timer").timer"
    rm -f "$timer.timer" "$timer.service"
    systemctl daemon-reload
  fi
  without_mail | put_settings
  echo "alerts: off"
}

case "${1:-}" in
  up) up ;;
  site) site "${2:-}" ;;
  manage) shift; compose "$home/current" exec app python manage.py "$@" ;;
  reading) case "${2:-}" in on | off) reading "$2" ;; *) die "usage: release.sh reading on | off" ;; esac ;;
  alerts) case "${2:-}" in on | off) "alerts_$2" ;; *) die "usage: release.sh alerts on | off" ;; esac ;;
  watch) shift; look "$@" ;;
  start) ready; compose "$home/current" up -d --wait --wait-timeout 180 && well || die "not well"; echo started ;;
  stop) compose "$home/current" stop ;;
  status) compose "$home/current" ps --all; well && echo well ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
