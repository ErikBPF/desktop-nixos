#!/usr/bin/env bash
# Remove only root-managed ignore symlinks left by the retired syncthing-fleet
# module. Each path is paired with its expected Nix store basename suffix.
set -euo pipefail

if (( $# == 0 || $# % 2 != 0 )); then
  echo "usage: $0 PATH EXPECTED_STORE_NAME ..." >&2
  exit 2
fi

while (( $# )); do
  path=$1
  expected=$2
  shift 2
  if [[ "$path" != */* || "$path" == */ || "$path" == */. || "$path" == */.. ]]; then
    echo "refusing invalid path: $path" >&2
    exit 2
  fi
  if [[ ! "$expected" =~ ^[A-Za-z0-9-]+$ ]]; then
    echo "refusing invalid expected name: $expected" >&2
    exit 2
  fi
  parent=${path%/*}
  name=${path##*/}
  [[ -d "$parent" ]] || continue
  (
    cd -P -- "$parent" || exit 0

    is_legacy_link() {
      local candidate=$1 target
      [[ -L "$candidate" ]] || return 1
      [[ "$(stat -c '%u' -- "$candidate" 2>/dev/null)" == 0 ]] || return 1
      target=$(readlink -- "$candidate") || return 1
      [[ "$target" =~ ^/nix/store/[0-9abcdfghijklmnpqrsvwxyz]{32}-${expected}$ ]]
    }

    # Leave regular files, directories, and non-matching symlinks untouched.
    is_legacy_link "$name" || exit 0

    stage=$(mktemp -d -- .retire-syncthing.XXXXXX) || exit 0
    restore_staged() {
      [[ -n "${stage:-}" ]] || return 0
      if [[ -L "$stage/entry" || -e "$stage/entry" ]]; then
        if ! mv -T -n -- "$stage/entry" "./$name" 2>/dev/null; then
          echo "warning: preserved unexpected $path in $PWD/$stage/entry" >&2
        fi
      fi
      if [[ -d "$stage" && ! -L "$stage/entry" && ! -e "$stage/entry" ]]; then
        rmdir -- "$stage" 2>/dev/null || true
      fi
    }
    trap restore_staged EXIT
    trap 'exit 130' INT TERM HUP

    mv -T -- "$name" "$stage/entry" || exit 0
    # Re-check in the private staging directory to handle a path swapped
    # between the initial check and the atomic move.
    if is_legacy_link "$stage/entry"; then
      rm -- "$stage/entry"
      rmdir -- "$stage"
      stage=
    fi
    exit 0
  )
done
