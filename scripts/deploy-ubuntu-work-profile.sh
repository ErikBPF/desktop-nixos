#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source_dir="$repo_root/profiles/ubuntu-work"
target="${UBUNTU_WORK_SSH_TARGET:-erik@192.168.122.74}"
ssh_options=(-o BatchMode=yes -o ConnectTimeout=10)

ssh "${ssh_options[@]}" "$target" '
  set -e
  if ! command -v nix >/dev/null || ! dpkg-query -W qemu-guest-agent >/dev/null 2>&1; then
    sudo apt-get update
    sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y nix-bin nix-setup-systemd qemu-guest-agent
  fi
  sudo usermod -aG nix-users "$USER"
  sudo systemctl enable --now nix-daemon.service
  sudo ln -sfn /usr/share/doc/nix-bin/examples/nix-profile-daemon.sh /etc/profile.d/nix.sh
  install -d -m 0700 "$HOME/.config/ubuntu-work-profile"
'

rsync --archive --delete -e "ssh -o BatchMode=yes -o ConnectTimeout=10" \
  "$source_dir/" "$target:.config/ubuntu-work-profile/"
rsync --archive -e "ssh -o BatchMode=yes -o ConnectTimeout=10" \
  "$repo_root/config/keyboard/us_qwerty-fr" "$target:.config/ubuntu-work-profile/qwerty-fr"

ssh "${ssh_options[@]}" "$target" '
  set -e
  for package in xpra xpra-audio xpra-client xpra-client-gtk3 xpra-codecs xpra-codecs-extras xpra-common xpra-html5 xpra-server xpra-x11; do
    if dpkg-query -W "$package" >/dev/null 2>&1; then
      sudo env DEBIAN_FRONTEND=noninteractive apt-get purge -y "$package"
    fi
  done
  sudo rm -f /etc/apt/sources.list.d/xpra.sources /usr/share/keyrings/xpra.asc
  install -d -m 0700 "$HOME/.config/nix"
  install -m 0600 "$HOME/.config/ubuntu-work-profile/nix.conf" "$HOME/.config/nix/nix.conf"
  cd "$HOME/.config/ubuntu-work-profile"
  nix build --profile "$HOME/.nix-profile" .#default
  install -d -m 0700 "$HOME/.config/autostart"
  rm -f "$HOME/.config/autostart/brave-browser.desktop"
  sudo install -m 0644 "$HOME/.config/ubuntu-work-profile/qwerty-fr" /usr/share/X11/xkb/symbols/qwerty-fr
  sudo install -m 0644 "$HOME/.nix-profile/share/ubuntu-work/sshd_config" /etc/ssh/sshd_config.d/90-nix-work.conf
  sudo /usr/sbin/sshd -t
  sudo systemctl reload ssh
  "$HOME/.nix-profile/bin/work-browser" --version
  "$HOME/.nix-profile/bin/ssh" -V
  "$HOME/.nix-profile/bin/tmux" -V
  for package in cloudflare-warp ampagent ds-agent; do
    dpkg-query -W "$package" >/dev/null
  done
  for service in warp-svc.service konea.service ds_agent.service tmxbc.service; do
    systemctl is-active --quiet "$service"
  done
'

# Connected WARP reloads its nftables firewall and drops local-network rules.
# Re-apply the 192.168.4.0/24 grant and route replies outside the WARP table.
ssh "${ssh_options[@]}" "$target" 'bash -s' <<'REMOTE'
set -euo pipefail
sudo tee /usr/local/sbin/ubuntu-work-lan-allow >/dev/null <<'SCRIPT'
#!/bin/sh
set -eu

LAN=192.168.4.0/24
TABLE=65743
DEV=enp1s0
GW=192.168.122.1
TAG='comment "ubuntu-work-lan-allow"'
NFT=/usr/sbin/nft
IP=/usr/sbin/ip

while :; do
  if ! "$IP" route show table "$TABLE" | grep -F "$LAN via $GW dev $DEV" >/dev/null; then
    "$IP" route replace "$LAN" via "$GW" dev "$DEV" table "$TABLE" || true
  fi

  if "$NFT" list chain inet cloudflare-warp input >/dev/null 2>&1; then
    if ! "$NFT" list chain inet cloudflare-warp input | grep -F "ip saddr $LAN accept $TAG" >/dev/null; then
      "$NFT" insert rule inet cloudflare-warp input ip saddr "$LAN" accept comment "ubuntu-work-lan-allow" || true
    fi
    if ! "$NFT" list chain inet cloudflare-warp output | grep -F "ip daddr $LAN accept $TAG" >/dev/null; then
      "$NFT" insert rule inet cloudflare-warp output ip daddr "$LAN" accept comment "ubuntu-work-lan-allow" || true
    fi
  fi

  sleep 2
done
SCRIPT
sudo chmod 0755 /usr/local/sbin/ubuntu-work-lan-allow
sudo tee /etc/systemd/system/ubuntu-work-lan-allow.service >/dev/null <<'UNIT'
[Unit]
Description=Allow 192.168.4.0/24 host access through the guest WARP firewall

[Service]
Type=simple
ExecStart=/usr/local/sbin/ubuntu-work-lan-allow
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now ubuntu-work-lan-allow.service
sudo systemctl restart ubuntu-work-lan-allow.service
for _ in $(seq 1 20); do
  if sudo /usr/sbin/ip route show table 65743 | grep -F "192.168.4.0/24 via 192.168.122.1 dev enp1s0" >/dev/null; then
    break
  fi
  sleep 0.5
done
sudo /usr/sbin/ip route show table 65743 | grep -F "192.168.4.0/24 via 192.168.122.1 dev enp1s0" >/dev/null
nft_verified=0
for _ in $(seq 1 20); do
  if sudo /usr/sbin/nft list chain inet cloudflare-warp input 2>/dev/null | grep -F 'ip saddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow"' >/dev/null &&
    sudo /usr/sbin/nft list chain inet cloudflare-warp output 2>/dev/null | grep -F 'ip daddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow"' >/dev/null; then
    nft_verified=1
    break
  fi
  if ! sudo /usr/sbin/nft list chain inet cloudflare-warp input >/dev/null 2>&1 &&
    warp-cli --accept-tos status 2>&1 | grep -E "Status update: (Disconnected|Unable)" >/dev/null; then
    break
  fi
  sleep 0.5
done
if [ "$nft_verified" -ne 1 ]; then
  warp_status="$(warp-cli --accept-tos status 2>&1 || true)"
  case "$warp_status" in
    *"Status update: Disconnected"*|*"Status update: Unable"*)
      echo ":: WARP disconnected; deferred 192.168.4.0/24 nft rule checks"
      ;;
    *)
      printf '%s\n' "$warp_status" >&2
      sudo /usr/sbin/nft list chain inet cloudflare-warp input 2>/dev/null | grep -F 'ip saddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow"' >/dev/null
      sudo /usr/sbin/nft list chain inet cloudflare-warp output 2>/dev/null | grep -F 'ip daddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow"' >/dev/null
      ;;
  esac
fi
systemctl is-active --quiet ubuntu-work-lan-allow.service
REMOTE
