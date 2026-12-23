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
read_source() {
  RESTIC_REPOSITORY="$source_repo" RESTIC_PASSWORD="$source_password" restic "$@"
}
snapshots=$(read_source snapshots --tag postgres --json)
start=$(date -d "$(jq -er 'max_by(.time).time' <<<"$snapshots")" +%s)
age=$(( $(date +%s) - start ))
(( age >= 0 && age < 108000 )) || { echo 'Stale PostgreSQL backup' >&2; exit 1; }
candidates=$(jq -er '
  select(all(.[]; .paths == ["/postgres.sql"] and (.id | test("^[0-9a-f]{64}$"))))
  | sort_by(.time)[] | [.id, (.original // .id), (.summary.total_bytes_processed | if type == "number" then . else 0 end)] | @tsv
' <<<"$snapshots")
selected=()
expected=()
largest=0
while read -r id original size; do
  [[ $size =~ ^[0-9]+$ ]] || continue
  if (( size == 0 || size * 5 < largest * 4 )); then continue; fi
  # Include the previous chunk in case the ending crosses a blob boundary.
  blobs=$(read_source cat tree "$id" | jq -er '
    .nodes | select(length == 1 and .[0].name == "postgres.sql") | .[0].content[-2:][]')
  complete=$(
    while read -r blob; do read_source cat blob "$blob" || exit 1; done <<<"$blobs" |
      tail -c 512 | perl -0777 -ne 'print /\n-- PostgreSQL database cluster dump complete\n--\n+\z/ ? 1 : 0'
  )
  [[ $complete == 1 ]] || continue
  if (( size > largest )); then largest=$size; fi
  selected+=("$id")
  expected+=("$original")
done <<<"$candidates"
latest=$(jq -er 'sort_by(.time)[-1].id' <<<"$snapshots")
if (( ${#selected[@]} == 0 )) || [[ ${selected[-1]} != "$latest" ]]; then
  echo 'Incomplete or shrunken PostgreSQL backup' >&2
  exit 1
fi
case ${1:?} in
  init) from_source init --copy-chunker-params >/dev/null ;;
  sync) ;;
  *) exit 2 ;;
esac
from_source copy "${selected[@]}" >/dev/null
accepted=$(printf '%s\n' "${expected[@]}" | jq -Rsc 'split("\n")[:-1]')
restic snapshots --json | jq -e --argjson accepted "$accepted" '
  all(.[]; .paths == ["/postgres.sql"] and (.tags | index("postgres")) != null) and
  (($accepted - [.[].original]) == [])' >/dev/null
restic check >/dev/null
printf 'Verified %d PostgreSQL snapshots including %.8s\n' "${#selected[@]}" "$latest"
