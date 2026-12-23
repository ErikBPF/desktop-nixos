#!/usr/bin/env bash
# Credentials come from the service environment. Never log repository URLs.
set -euo pipefail
umask 077
source_repo=${RESTIC_FROM_REPOSITORY:?}
source_password=${RESTIC_FROM_PASSWORD:?}
unset RESTIC_FROM_REPOSITORY RESTIC_FROM_PASSWORD
from_source() {
  RESTIC_FROM_REPOSITORY="$source_repo" RESTIC_FROM_PASSWORD="$source_password" restic "$@"
}
snapshots=$(RESTIC_REPOSITORY="$source_repo" RESTIC_PASSWORD="$source_password" restic snapshots --tag postgres --json)
# Refuse to certify a missing, future, more than 30h old or unexpectedly small dump.
start=$(date -d "$(jq -er 'max_by(.time).time' <<<"$snapshots")" +%s)
latest=$(jq -er --argjson start "$start" '
  sort_by(.time) | .[-1] as $last |
  select(all(.[]; .paths == ["/postgres.sql"])) |
  select(now >= $start and now - $start < 108000) |
  select($last.summary.total_bytes_processed > 0 and
    $last.summary.total_bytes_processed >= (map(.summary.total_bytes_processed) | max) * 0.8) |
  $last.id' <<<"$snapshots") || { echo 'PostgreSQL backup missing, stale or shrunken' >&2; exit 1; }
case ${1:?} in
  init) from_source init --copy-chunker-params >/dev/null ;;
  sync) ;;
  *) exit 2 ;;
esac
ids=$(jq -er '.[].id | select(test("^[0-9a-f]{64}$"))' <<<"$snapshots")
mapfile -t selected <<<"$ids"
[[ ${#selected[@]} == "$(jq length <<<"$snapshots")" ]]
from_source copy "${selected[@]}" >/dev/null
actual=$(restic snapshots --json)
jq -se '
  (.[0] | map(.original // .id)) as $expected |
  (.[1] | all(.[]; .paths == ["/postgres.sql"] and (.tags | index("postgres")) != null)) and
  (($expected - [.[1][].original]) == [])' >/dev/null <<<"$snapshots
$actual"
restic check >/dev/null
printf 'Verified %d PostgreSQL snapshots including %.8s\n' "$(jq length <<<"$snapshots")" "$latest"
