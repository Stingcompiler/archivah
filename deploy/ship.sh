#!/usr/bin/env bash
# From the developer's machine: builds the pages here, sends what is committed, and starts it on the server.
#   deploy/ship.sh <ssh host> [domain, the first time]
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
host="${1:?usage: ship.sh <ssh host> [domain]}" domain="${2:-}"
[ -z "$(git status --porcelain)" ] || { echo "ship: commit first. Only committed files are sent" >&2; exit 1; }
[[ "$domain" =~ ^[a-z0-9.-]*$ ]] || { echo "ship: not a domain: $domain" >&2; exit 1; }
release="$(git show -s --format=%cd --date=format:%Y%m%d-%H%M%S HEAD)-$(git rev-parse --short HEAD)"
folder="/opt/archivah/releases/$release"

[ -n "${ARCHIVAH_SKIP_WEB:-}" ] || (cd web && npm ci --silent --no-fund --no-audit && npm run build >/dev/null)
[ -f web/out/sw.js ] || { echo "ship: the pages were not built" >&2; exit 1; }
work="$(mktemp -d)"
trap 'rm -rf "${work:?}"' EXIT
git archive HEAD server tools/backup deploy | tar -x -C "$work"
mkdir -p "$work/web"
cp -R web/out "$work/web/out"
ssh "$host" "sudo mkdir -p -m 755 '$folder' && sudo tar -xz --no-same-owner -C '$folder'" < <(COPYFILE_DISABLE=1 tar -cz -C "$work" .)
ssh "$host" "sudo ARCHIVAH_DOMAIN='$domain' '$folder/deploy/release.sh' up"
