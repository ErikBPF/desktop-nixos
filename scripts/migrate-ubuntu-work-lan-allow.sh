#!/usr/bin/env bash
set -euo pipefail

# One-time explicit migration from the previous untagged grants/route.
# Run after the new helper is deployed so tagged replacements already exist.
target="${UBUNTU_WORK_SSH_TARGET:-erik@192.168.122.74}"
ssh_options=(-o BatchMode=yes -o ConnectTimeout=10)

ssh "${ssh_options[@]}" "$target" 'bash -s' <<'REMOTE'
set -euo pipefail
LAN=192.168.4.0/24
TABLE=65743
DEV=enp1s0
GW=192.168.122.1
PROTO=197
TAG='comment "ubuntu-work-lan-allow"'

nft_chain_output() {
  local chain="$1" output
  if output="$(sudo /usr/sbin/nft -a list chain inet cloudflare-warp "$chain" 2>&1)"; then
    printf '%s\n' "$output"
    return 0
  fi
  if [[ "$output" == *"No such file or directory"* ]]; then
    return 0
  fi
  printf 'migrate: nft lookup failed for %s: %s\n' "$chain" "$output" >&2
  return 1
}

ip_table_output() {
  local output
  if output="$(sudo /usr/sbin/ip route show table 65743 2>&1)"; then
    printf '%s\n' "$output"
    return 0
  fi
  if [[ "$output" == *"FIB table does not exist"* ]]; then
    return 0
  fi
  printf 'migrate: route lookup failed: %s\n' "$output" >&2
  return 1
}

rule_for() {
  local chain="$1"
  if [[ "$chain" == "input" ]]; then
    printf 'ip saddr %s accept' "$LAN"
  else
    printf 'ip daddr %s accept' "$LAN"
  fi
}

has_tagged_grant() {
  local chain="$1" output="$2" want
  want="$(rule_for "$chain") $TAG"
  printf '%s\n' "$output" | awk -v want="$want" '
    {
      line=$0
      sub(/[[:space:]]*# handle [0-9]+[[:space:]]*$/, "", line)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      if (line == want) found=1
    }
    END {exit !found}'
}

legacy_handles() {
  local chain="$1" output="$2" legacy
  legacy="$(rule_for "$chain")"
  printf '%s\n' "$output" | awk -v legacy="$legacy" '
    {
      line=$0
      sub(/[[:space:]]*# handle [0-9]+[[:space:]]*$/, "", line)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      if (line == legacy) print $NF
    }'
}

classify_route() {
  local output="$1" lines count line
  lines="$(printf '%s\n' "$output" | awk -v lan="$LAN" '($1 == lan || $2 == lan)')"
  count="$(printf '%s\n' "$lines" | awk 'NF {n++} END {print n+0}')"
  if [[ "$count" -eq 0 ]]; then
    printf 'missing\n'
    return 0
  fi
  if [[ "$count" -ne 1 ]]; then
    printf 'mixed\n'
    return 0
  fi
  line="$(printf '%s\n' "$lines" | awk '{$1=$1; print}')"
  if [[ "$line" == "$LAN via $GW dev $DEV proto $PROTO" ]]; then
    printf 'owned\n'
  elif [[ "$line" == "$LAN via $GW dev $DEV" ]]; then
    printf 'legacy\n'
  else
    printf 'foreign\n'
  fi
}

input_output=""
output_output=""
if ! input_output="$(nft_chain_output input)"; then
  exit 1
fi
if ! output_output="$(nft_chain_output output)"; then
  exit 1
fi
if ! has_tagged_grant input "$input_output" || ! has_tagged_grant output "$output_output"; then
  echo "migrate: tagged WARP grants missing; deploy ubuntu-work-profile before migrating" >&2
  exit 1
fi
if ! route_output="$(ip_table_output)"; then
  exit 1
fi
route_state="$(classify_route "$route_output")"
case "$route_state" in
  owned)
    ;;
  legacy)
    sudo /usr/sbin/ip route replace "$LAN" via "$GW" dev "$DEV" table "$TABLE" proto "$PROTO"
    ;;
  missing)
    sudo /usr/sbin/ip route add "$LAN" via "$GW" dev "$DEV" table "$TABLE" proto "$PROTO"
    ;;
  mixed)
    echo "migrate: multiple routes exist for $LAN; refusing migration" >&2
    exit 1
    ;;
  foreign)
    echo "migrate: ambiguous or foreign route exists for $LAN; refusing migration" >&2
    exit 1
    ;;
  *)
    echo "migrate: unexpected route state: $route_state" >&2
    exit 1
    ;;
esac

if ! route_output="$(ip_table_output)"; then
  exit 1
fi
route_state="$(classify_route "$route_output")"
if [[ "$route_state" != "owned" ]]; then
  echo "migrate: route migration incomplete: $route_state" >&2
  exit 1
fi

for chain in input output; do
  if ! output="$(nft_chain_output "$chain")"; then
    exit 1
  fi
  handles="$(legacy_handles "$chain" "$output")"
  for handle in $handles; do
    sudo /usr/sbin/nft delete rule inet cloudflare-warp "$chain" handle "$handle" || true
  done
done

for chain in input output; do
  if ! output="$(nft_chain_output "$chain")"; then
    exit 1
  fi
  if ! has_tagged_grant "$chain" "$output"; then
    echo "migrate: tagged WARP $chain grant missing after migration" >&2
    exit 1
  fi
  if [[ -n "$(legacy_handles "$chain" "$output")" ]]; then
    echo "migrate: legacy untagged WARP $chain grant remains" >&2
    exit 1
  fi
done
REMOTE
