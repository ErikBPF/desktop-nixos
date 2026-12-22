#!/usr/bin/env bash
set -euo pipefail

# Run before reverting the Ubuntu work LAN-allow change. Remove the guest
# helper, owned route, and tagged firewall grants, then verify normal WARP policy.
# If the LAN SSH path depends on those grants, use the guest-local entrypoint
# from `just ubuntu-work-console`: /usr/local/sbin/ubuntu-work-rollback-lan-allow
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
target="${UBUNTU_WORK_SSH_TARGET:-erik@192.168.122.74}"
ssh_options=(-o BatchMode=yes -o ConnectTimeout=10)

ssh "${ssh_options[@]}" "$target" 'bash -s' < "$script_dir/rollback-ubuntu-work-lan-allow-guest.sh"
