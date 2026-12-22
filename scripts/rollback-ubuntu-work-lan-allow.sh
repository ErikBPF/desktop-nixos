#!/usr/bin/env bash
set -euo pipefail

# Run before reverting the Ubuntu work LAN-allow change. Remove the guest
# helper, route override, and firewall grants, then verify normal WARP policy.
target="${UBUNTU_WORK_SSH_TARGET:-erik@192.168.122.74}"
ssh_options=(-o BatchMode=yes -o ConnectTimeout=10)

ssh "${ssh_options[@]}" "$target" 'bash -s' <<'REMOTE'
set -euo pipefail
sudo systemctl disable --now ubuntu-work-lan-allow.service 2>/dev/null || true
sudo rm -f /etc/systemd/system/ubuntu-work-lan-allow.service /usr/local/sbin/ubuntu-work-lan-allow
sudo systemctl daemon-reload
sudo /usr/sbin/ip route del 192.168.4.0/24 via 192.168.122.1 dev enp1s0 table 65743 2>/dev/null || true

for spec in "input:ip saddr 192.168.4.0/24 accept" "output:ip daddr 192.168.4.0/24 accept"; do
  chain="${spec%%:*}"
  match="${spec#*:}"
  if output="$(sudo /usr/sbin/nft -a list chain inet cloudflare-warp "$chain" 2>&1)"; then
    :
  elif [[ "$output" == *"No such file or directory"* ]]; then
    continue
  else
    printf '%s\n' "$output" >&2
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
if sudo /usr/sbin/ip route show table 65743 2>/dev/null | grep -F "192.168.4.0/24 via 192.168.122.1 dev enp1s0" >/dev/null; then
  echo "rollback: WARP table route for 192.168.4.0/24 is still present" >&2
  exit 1
fi
if sudo /usr/sbin/nft list chain inet cloudflare-warp input 2>/dev/null | grep -F "ip saddr 192.168.4.0/24 accept" >/dev/null; then
  echo "rollback: WARP input grant for 192.168.4.0/24 is still present" >&2
  exit 1
fi
if sudo /usr/sbin/nft list chain inet cloudflare-warp output 2>/dev/null | grep -F "ip daddr 192.168.4.0/24 accept" >/dev/null; then
  echo "rollback: WARP output grant for 192.168.4.0/24 is still present" >&2
  exit 1
fi
REMOTE
