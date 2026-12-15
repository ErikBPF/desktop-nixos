#!/usr/bin/env bash
# Exercise the evaluated service with a synthetic producer in private storage.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export STATE_DIRECTORY="$tmp/state" OBSERVER="$tmp/observer"
export BASH_ROOT
BASH_ROOT=$(dirname "$(dirname "$(command -v bash)")")
mkdir "$STATE_DIRECTORY"
# The evaluated service expands these test variables at runtime.
# shellcheck disable=SC2016
nix eval --impure --raw --expr '
  let module = import ./modules/hosts/discovery/_audit-observation.nix "$OBSERVER" {pkgs.bash = "$BASH_ROOT";};
  in module.systemd.services.openbao-audit-observation.script
' > "$tmp/service"
cat > "$OBSERVER" <<'EOF'
echo ran >> "$STATE_DIRECTORY/runs"
printf '{"window_end_seconds":%s,"approle_issuance":{"successful_responses":%s}}\n' "$WINDOW" "$ISSUED"
EOF
run() {
  WINDOW=$1 ISSUED=$2 bash -e "$tmp/service"
}
cd "$STATE_DIRECTORY"
run 100 0
cp latest.json expected
printf '#!/bin/sh\nexit 1\n' > "$tmp/ln"
chmod 700 "$tmp/ln"
if PATH="$tmp:$PATH" run 101 1; then exit 1; fi
if PATH="$tmp:$PATH" run 102 0; then exit 1; fi
cmp latest.json expected
test "$(wc -l < runs)" -eq 2
run 103 0
test "$(jq .window_end_seconds issuance-101.json)" = 101
test "$(jq .window_end_seconds latest.json)" = 103
test "$(stat -c %a issuance-101.json)" = 600
test ! -e issuance-103.json

# A failure after linking leaves pending and its receipt sharing one inode.
mv "$tmp/ln" "$tmp/mv"
if PATH="$tmp:$PATH" run 104 1; then exit 1; fi
test pending.json -ef issuance-104.json
test "$(jq .window_end_seconds latest.json)" = 103
run 105 0
test "$(jq .window_end_seconds issuance-104.json)" = 104
test "$(jq .window_end_seconds latest.json)" = 105
test ! -e pending.json

# A conflicting replay must preserve the original report and stop collection.
if run 104 2; then exit 1; fi
test "$(jq .approle_issuance.successful_responses issuance-104.json)" = 1
test "$(jq .approle_issuance.successful_responses pending.json)" = 2
test "$(jq .window_end_seconds latest.json)" = 105
