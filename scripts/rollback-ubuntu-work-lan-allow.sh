#!/usr/bin/env bash
set -euo pipefail

# Run before reverting the Ubuntu work LAN-allow change. Remove the guest
# helper, route override, and firewall grants, then verify normal WARP policy.
target="${UBUNTU_WORK_SSH_TARGET:-erik@192.168.122.74}"
ssh_options=(-o BatchMode=yes -o ConnectTimeout=10)

ssh "${ssh_options[@]}" "$target" 'bash -s' <<'REMOTE'
set -euo pipefail
LAN=192.168.4.0/24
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

sudo systemctl disable --now ubuntu-work-lan-allow.service 2>/dev/null || true
sudo rm -f /etc/systemd/system/ubuntu-work-lan-allow.service /usr/local/sbin/ubuntu-work-lan-allow
sudo systemctl daemon-reload
sudo /usr/sbin/ip route del 192.168.4.0/24 via 192.168.122.1 dev enp1s0 table 65743 2>/dev/null || true

for spec in \
  "input:ip saddr $LAN accept $TAG" \
  "output:ip daddr $LAN accept $TAG"; do
  chain="${spec%%:*}"
  match="${spec#*:}"
  if ! output="$(nft_chain_output "$chain")"; then
    exit 1
  fi
  handles="$(printf '%s\n' "$output" | awk -v needle="$match" 'index($0, needle) {print $NF}')"
  for handle in $handles; do
    sudo /usr/sbin/nft delete rule inet cloudflare-warp "$chain" handle "$handle" || true
  done
done

test ! -e /usr/local/sbin/ubuntu-work-lan-allow
test ! -e /etc/systemd/system/ubuntu-work-lan-allow.service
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
if printf '%s\n' "$route_output" | grep -F "192.168.4.0/24 via 192.168.122.1 dev enp1s0" >/dev/null; then
  echo "rollback: WARP table route for 192.168.4.0/24 is still present" >&2
  exit 1
fi
for chain in input output; do
  if ! chain_output="$(nft_chain_output "$chain")"; then
    exit 1
  fi
  if printf '%s\n' "$chain_output" | grep -F "$TAG" >/dev/null; then
    echo "rollback: WARP $chain grant for 192.168.4.0/24 is still present" >&2
    exit 1
  fi
done
REMOTE
