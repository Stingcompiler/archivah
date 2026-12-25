#!/usr/bin/env bash
# The encrypted home of the database and the files, as root. The passphrase is asked for here and is kept nowhere.
#   vault.sh create [GB]   once: makes it, moves the data in, and starts the app (default 8)
#   vault.sh open          after every restart of the server. The app stays off until then
#   vault.sh grow <GB>     more room, while the app runs
#   vault.sh status
set -euo pipefail
image=/srv/archivah/vault.img data=/srv/archivah/data name=archivah
release=/opt/archivah/current/deploy/release.sh
die() { echo "vault: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "run it with sudo"

attach() {
  [ -e "/dev/mapper/$name" ] || cryptsetup open --type luks2 "$image" "$name"
  mount -o nodev,nosuid,noexec "/dev/mapper/$name" "$1"
}
room() { # GB wanted: 3 more must stay for the rest of the server
  [[ "$1" =~ ^[0-9]+$ ]] || die "how many GB?"
  [ "$(df --output=avail -BG /srv | tail -1 | tr -dc 0-9)" -ge $(($1 + 3)) ] || die "the disk has no room for $1 GB"
}

plain() { # what a create that did not finish leaves
  [ ! -e /srv/archivah/data.old ] || echo "vault: AN UNENCRYPTED COPY is still in /srv/archivah/data.old. Remove it once the app is well" >&2
}

create() {
  local size="${1:-8}" fresh=/srv/archivah/vault.new old=/srv/archivah/data.old
  [ ! -e "$image" ] || die "it is already there: $image"
  [ -d "$data/db" ] || die "install the app first"
  [ ! -e "$old" ] || die "$old is left from an earlier try. Look at it first"
  room "$size"
  echo "Choose a long passphrase and keep it outside this server. Without it nobody can bring the data back."
  rm -f "$image.new"
  (umask 077; fallocate -l "${size}G" "$image.new")
  # 256 MB to work out the key, not the usual 1 GB: this server is shared, and has no swap.
  cryptsetup luksFormat --type luks2 --pbkdf-memory 262144 --verify-passphrase --batch-mode "$image.new"
  echo "Once more, to open it:"
  cryptsetup open --type luks2 "$image.new" "$name"
  trap 'umount "$fresh" 2>/dev/null; cryptsetup close "$name" 2>/dev/null; rm -f "$image.new"; echo "vault: not made. The data is where it was" >&2; "$release" start' EXIT
  mkfs.ext4 -q -m 1 "/dev/mapper/$name"
  mkdir -p "$fresh"
  mount "/dev/mapper/$name" "$fresh"
  "$release" stop
  cp -a "$data/." "$fresh/"
  chmod 711 "$fresh"
  diff -r --no-dereference "$data" "$fresh" --exclude lost+found >/dev/null || die "the copy is not the same"
  umount "$fresh"
  rmdir "$fresh"
  trap - EXIT
  mv "$data" "$old"
  mkdir -m 711 "$data"
  chattr +i "$data" # nothing can be written here while the vault is closed
  mv "$image.new" "$image"
  mount -o nodev,nosuid,noexec "/dev/mapper/$name" "$data"
  "$release" start || die "the data is encrypted, but the app did not start. The plain copy stays in $old until it does"
  rm -rf "${old:?}" # the plain copy, only after the app runs on the encrypted one
  echo "The data is encrypted. After every restart of the server: sudo $(dirname "$release")/vault.sh open"
}

open_() {
  [ -e "$image" ] || die "there is none. Make it with: vault.sh create"
  mountpoint -q "$data" || attach "$data"
  "$release" start
  plain
}

grow() {
  local size="${1:-}" now
  mountpoint -q "$data" || die "open it first"
  [[ "$size" =~ ^[0-9]+$ ]] || die "how many GB?"
  now=$(($(stat -c %s "$image") / 1073741824))
  [ "$size" -ge "$now" ] || die "it has $now GB already" # equal: a grow that stopped halfway goes on
  room $((size - now))
  fallocate -l "${size}G" "$image"
  losetup -c "$(losetup -j "$image" -O NAME -n | head -1)"
  cryptsetup resize "$name"
  resize2fs "/dev/mapper/$name"
}

case "${1:-}" in
  create) create "${2:-}" ;;
  open) open_ ;;
  grow) grow "${2:-}" ;;
  status)
    [ -e "$image" ] || die "none: the data is not encrypted"
    plain
    if mountpoint -q "$data"; then df -h "$data" | tail -1; else echo closed; exit 1; fi ;;
  *) sed -n '2,7p' "$0"; exit 2 ;;
esac
