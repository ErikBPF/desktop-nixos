#!/usr/bin/env bash
set -euo pipefail
case ${1:?} in
  media)
    mount=/home/erik/vault
    identity='d026033d-158d-49ca-9ff9-dd2d5c8a21dc /'
    repo=$mount/restic/postgres
    ;;
  orion)
    mount=/projects
    identity='d4511ef9-7f62-4f0f-86d2-ee015344c289 /projects'
    repo=$mount/restic-discovery
    ;;
  *) exit 2 ;;
esac
[[ $(findmnt -rn -M "$mount" -o UUID,FSROOT) == "$identity" ]]
[[ $(realpath -m "$repo") == "$repo" ]]
# A nested mount can redirect an otherwise canonical path.
ancestor=$repo
if [[ $1 == orion ]]; then ancestor=$repo/repo; fi
while [[ ! -e $ancestor && $ancestor != "$mount" ]]; do ancestor=${ancestor%/*}; done
mount_id=$(findmnt -rn -M "$mount" -o ID)
[[ -n $mount_id && $(findmnt -rn -T "$ancestor" -o ID) == "$mount_id" ]]
# A full target must still allow a read-only recovery.
access=${2:-write}
if [[ $access != read ]]; then
  free=$(df -B1 --output=avail "$mount" | tail -1)
  used=0
  if [[ -e $repo ]]; then used=$(du -sb "$repo" | cut -f1); fi
  if (( free < 80 * 1024 ** 3 || used >= 64 * 1024 ** 3 )); then
    [[ $access == serve ]] || exit 1
    access=read
  fi
fi
