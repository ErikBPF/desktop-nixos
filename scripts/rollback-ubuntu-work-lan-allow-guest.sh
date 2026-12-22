#!/usr/bin/env bash
set -euo pipefail

# Guest-local rollback payload. Run from the guest console via
# /usr/local/sbin/ubuntu-work-rollback-lan-allow when the LAN SSH path itself
# depends on the grants being removed.
LAN=192.168.4.0/24
PROTO=197
DEV=enp1s0
GW=192.168.122.1
TAG='comment "ubuntu-work-lan-allow"'
HELPER_PATH="${UBUNTU_WORK_HELPER:-/usr/local/sbin/ubuntu-work-lan-allow}"
ROLLBACK_PATH="${UBUNTU_WORK_ROLLBACK:-/usr/local/sbin/ubuntu-work-rollback-lan-allow}"
UNIT_PATH="${UBUNTU_WORK_UNIT:-/etc/systemd/system/ubuntu-work-lan-allow.service}"

nft_chain_output() {
  local chain="$1" output
  if output="$(sudo /usr/sbin/nft -a list chain inet cloudflare-warp "$chain" 2>&1)"; then
    printf '%s\n' "$output"
    return 0
  fi
  if [[ "$output" == *"No such file or directory"* ]]; then
    return 0
  fi
  printf 'rollback: nft lookup failed for %s: %s\n' "$chain" "$output" >&2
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
  printf 'rollback: route lookup failed: %s\n' "$output" >&2
  return 1
}

tagged_handles() {
  local chain="$1" output="$2" legacy
  if [[ "$chain" == "input" ]]; then
    legacy="ip saddr $LAN accept"
  else
    legacy="ip daddr $LAN accept"
  fi
  printf '%s\n' "$output" | awk -v needle="$legacy $TAG" '
    {
      line=$0
      sub(/[[:space:]]*# handle [0-9]+[[:space:]]*$/, "", line)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      if (line == needle) print $NF
    }'
}

legacy_grants() {
  local chain="$1" output="$2" legacy
  if [[ "$chain" == "input" ]]; then
    legacy="ip saddr $LAN accept"
  else
    legacy="ip daddr $LAN accept"
  fi
  printf '%s\n' "$output" | awk -v legacy="$legacy" '
    {
      line=$0
      sub(/[[:space:]]*# handle [0-9]+[[:space:]]*$/, "", line)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      if (line == legacy) print $NF
    }'
}

ssh_client_ip() {
  local ssh_connection="${SSH_CONNECTION:-}"
  printf '%s' "${ssh_connection%% *}"
}

guard_ssh_source() {
  local client_ip warp_status chain_output
  client_ip="$(ssh_client_ip)"
  if [[ "$client_ip" != 192.168.4.* ]]; then
    return 0
  fi
  warp_status="$(warp-cli --accept-tos status 2>&1 || true)"
  case "$warp_status" in
    *"Status update: Disconnected"*|*"Status update: Unable"*) ;;
    *)
      echo "rollback: refusing LAN-sourced SSH ($client_ip) while WARP is connected; use an independent management path such as just ubuntu-work-console" >&2
      return 1
      ;;
  esac
  if chain_output="$(sudo /usr/sbin/nft list chain inet cloudflare-warp input 2>&1)"; then
    echo "rollback: refusing LAN-sourced SSH ($client_ip) while the WARP firewall is loaded; use an independent management path such as just ubuntu-work-console" >&2
    return 1
  fi
  if [[ "$chain_output" != *"No such file or directory"* ]]; then
    printf 'rollback: unable to inspect the WARP firewall: %s\n' "$chain_output" >&2
    return 1
  fi
  return 0
}

main() {
  guard_ssh_source

  sudo systemctl disable --now ubuntu-work-lan-allow.service 2>/dev/null || true
  sudo rm -f "$UNIT_PATH" "$HELPER_PATH"
  sudo systemctl daemon-reload
  sudo /usr/sbin/ip route del "$LAN" proto "$PROTO" table 65743 2>/dev/null || true

  for chain in input output; do
    if ! output="$(nft_chain_output "$chain")"; then
      exit 1
    fi
    handles="$(tagged_handles "$chain" "$output")"
    for handle in $handles; do
      sudo /usr/sbin/nft delete rule inet cloudflare-warp "$chain" handle "$handle" || true
    done
  done

  test ! -e "$HELPER_PATH"
  test ! -e "$UNIT_PATH"
  if systemctl is-enabled --quiet ubuntu-work-lan-allow.service 2>/dev/null; then
    echo "rollback: ubuntu-work-lan-allow.service is still enabled" >&2
    exit 1
  fi
  if systemctl is-active --quiet ubuntu-work-lan-allow.service 2>/dev/null; then
    echo "rollback: ubuntu-work-lan-allow.service is still active" >&2
    exit 1
  fi
  if ! route_output="$(ip_table_output)"; then
    exit 1
  fi
  route_state="$(printf '%s\n' "$route_output" | awk -v lan="$LAN" -v gw="$GW" -v dev="$DEV" -v proto="$PROTO" '
    ($1 == lan || $2 == lan) {
      via=devok=hasproto=pt=0
      for (i = 1; i < NF; i++) {
        if ($i == "via" && $(i + 1) == gw) via=1
        if ($i == "dev" && $(i + 1) == dev) devok=1
        if ($i == "proto") {
          hasproto=1
          if ($(i + 1) == proto) pt=1
        }
      }
      if (pt) owned=1
      else if (!hasproto && via && devok) ambiguous=1
    }
    END {
      if (owned) print "owned"
      else if (ambiguous) print "ambiguous"
    }')"
  if [[ "$route_state" == "owned" ]]; then
    echo "rollback: helper route for 192.168.4.0/24 is still present" >&2
    exit 1
  fi
  if [[ "$route_state" == "ambiguous" ]]; then
    echo "rollback: unmarked legacy route for 192.168.4.0/24 is still present" >&2
    exit 1
  fi
  for chain in input output; do
    if ! chain_output="$(nft_chain_output "$chain")"; then
      exit 1
    fi
    if [[ -n "$(tagged_handles "$chain" "$chain_output")" ]]; then
      echo "rollback: WARP $chain grant for 192.168.4.0/24 is still present" >&2
      exit 1
    fi
    if [[ -n "$(legacy_grants "$chain" "$chain_output")" ]]; then
      echo "rollback: legacy untagged WARP $chain grant remains; clean up explicitly before rollback" >&2
      exit 1
    fi
  done
  sudo rm -f "$ROLLBACK_PATH"
  test ! -e "$ROLLBACK_PATH"
}

if [[ "${BASH_SOURCE[0]:-$0}" == "${0}" ]]; then
  main "$@"
fi
