#!/usr/bin/env bash
set -euo pipefail
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export RESTIC_PASSWORD=disposable RESTIC_CACHE_DIR="$work/cache"
source_repo="$work/source"
export RESTIC_REPOSITORY="$work/copy"
restic -r "$source_repo" init >/dev/null
backup() {
  restic -r "$source_repo" backup --stdin --stdin-filename "$1" --tag "$2" >/dev/null
}
echo unrelated | backup other.sql configs
dump() { printf '%010000d\n-- PostgreSQL database cluster dump complete\n--\n\n' 1; }
echo partial | backup postgres.sql postgres
copy() { RESTIC_FROM_REPOSITORY="$source_repo" RESTIC_FROM_PASSWORD=$RESTIC_PASSWORD bash scripts/postgres-copy.sh "$@"; }
if RESTIC_REPOSITORY="$work/invalid" copy init; then echo 'accepted incomplete first snapshot' >&2; exit 1; fi
test ! -e "$work/invalid/config"
sleep 1
dump | backup postgres.sql postgres
restic() {
  if [[ $1 == snapshots && ${2:-} == --tag ]]; then
    command restic "$@" | jq 'sort_by(.time) | del(.[env.MISSING | tonumber].summary.total_bytes_processed)'
  else
    command restic "$@"
  fi
}
export -f restic
if MISSING=-1 RESTIC_REPOSITORY="$work/no-size" copy init; then echo 'accepted latest without size' >&2; exit 1; fi
MISSING=0 copy init
unset -f restic
copy sync
copy sync
restic snapshots --json | jq -e 'length==1 and .[0].paths==["/postgres.sql"]' >/dev/null
restic dump latest /postgres.sql | cmp - <(dump)
sleep 1
# Publish a partial dump between selection and transfer.
restic() {
  if [[ $1 == copy ]]; then
    echo partial | command restic -r "$RESTIC_FROM_REPOSITORY" backup --stdin --stdin-filename postgres.sql --tag postgres >/dev/null
  fi
  command restic "$@"
}
export -f restic
copy sync
unset -f restic
test "$(restic snapshots --json | jq length)" = 1
if copy sync; then echo 'accepted truncated dump' >&2; exit 1; fi
test "$(restic snapshots --json | jq length)" = 1

sleep 1
dump | backup postgres.sql postgres
copy sync
test "$(restic snapshots --json | jq length)" = 2

# Stop before accessing an unmounted disk or a different subvolume.
mkdir "$work/bin"
printf '#!/bin/sh\necho "d4511ef9-7f62-4f0f-86d2-ee015344c289 /models"\n' >"$work/bin/findmnt"
chmod +x "$work/bin/findmnt"
for disk in media orion; do
  if PATH="$work/bin:$PATH" bash scripts/postgres-storage.sh "$disk"; then exit 1; fi
done
printf '#!/bin/sh\necho "d4511ef9-7f62-4f0f-86d2-ee015344c289 /projects"\n' >"$work/bin/findmnt"
printf '#!/bin/sh\necho 1024\n' >"$work/bin/df"
chmod +x "$work/bin/df"
if PATH="$work/bin:$PATH" bash scripts/postgres-storage.sh orion; then exit 1; fi
PATH="$work/bin:$PATH" bash scripts/postgres-storage.sh orion read
cat >"$work/bin/findmnt" <<'SH'
#!/bin/sh
case "$*" in
  *UUID*) echo 'd4511ef9-7f62-4f0f-86d2-ee015344c289 /projects' ;;
  *-M*) echo 123 ;;
  *) echo 456 ;;
esac
SH
if PATH="$work/bin:$PATH" bash scripts/postgres-storage.sh orion read; then echo 'accepted nested mount' >&2; exit 1; fi
