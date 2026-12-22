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
# Install the independent guest recovery entrypoint before enabling the helper.
ssh "${ssh_options[@]}" "$target" \
  'sudo install -m 0755 /dev/stdin /usr/local/sbin/ubuntu-work-rollback-lan-allow && sudo test -x /usr/local/sbin/ubuntu-work-rollback-lan-allow' \
  < "$repo_root/scripts/rollback-ubuntu-work-lan-allow-guest.sh"
ssh "${ssh_options[@]}" "$target" 'bash -s' <<'REMOTE'
set -euo pipefail
route_state() {
  local output
  if ! output="$(sudo /usr/sbin/ip route show table 65743 2>&1)"; then
    if [[ "$output" == *"FIB table does not exist"* ]]; then
      printf 'missing\n'
      return 0
    fi
    printf 'deploy: route lookup failed: %s\n' "$output" >&2
    return 1
  fi
  printf '%s\n' "$output" | awk -v lan="192.168.4.0/24" -v gw="192.168.122.1" -v dev="enp1s0" -v proto="197" '
    ($1 == lan || $2 == lan) {
      via=devok=hasproto=badproto=0
      for (i = 1; i < NF; i++) {
        if ($i == "via" && $(i + 1) == gw) via=1
        if ($i == "dev" && $(i + 1) == dev) devok=1
        if ($i == "proto") {
          hasproto=1
          if ($(i + 1) != proto) badproto=1
        }
      }
      if (via && devok && !badproto) ok=1
      else conflict=1
    }
    END {
      if (conflict) print "conflict"
      else if (!ok) print "missing"
    }'
}
has_tagged_grant() {
  local chain="$1" output="$2" want
  if [[ "$chain" == "input" ]]; then
    want='ip saddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow"'
  else
    want='ip daddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow"'
  fi
  printf '%s\n' "$output" | awk -v want="$want" '
    {
      line=$0
      sub(/[[:space:]]*# handle [0-9]+[[:space:]]*$/, "", line)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      if (line == want) found=1
    }
    END {exit !found}'
}
tagged_grant_present() {
  local chain="$1" output
  output="$(sudo /usr/sbin/nft -a list chain inet cloudflare-warp "$chain" 2>/dev/null)" || return 1
  has_tagged_grant "$chain" "$output"
}
preflight_route="$(route_state)"
if [[ "$preflight_route" == "conflict" ]]; then
  echo ":: WARP table 65743 route conflict before activation; refusing deploy" >&2
  exit 1
fi
sudo tee /usr/local/sbin/ubuntu-work-lan-allow >/dev/null <<'SCRIPT'
#!/bin/sh
set -eu

LAN=192.168.4.0/24
TABLE=65743
DEV=enp1s0
GW=192.168.122.1
PROTO=197
TAG='comment "ubuntu-work-lan-allow"'
NFT=/usr/sbin/nft
IP=/usr/sbin/ip

route_has_desired_owned() {
  printf '%s\n' "$1" | awk -v gw="$GW" -v dev="$DEV" -v proto="$PROTO" '
    {
      via=devok=pt=0
      for (i = 1; i < NF; i++) {
        if ($i == "via" && $(i + 1) == gw) via=1
        if ($i == "dev" && $(i + 1) == dev) devok=1
        if ($i == "proto" && $(i + 1) == proto) pt=1
      }
      if (via && devok && pt) found=1
    }
    END {exit !found}'
}

route_has_proto() {
  printf '%s\n' "$1" | awk -v proto="$PROTO" '
    {
      for (i = 1; i < NF; i++) {
        if ($i == "proto" && $(i + 1) == proto) found=1
      }
    }
    END {exit !found}'
}

has_tagged_rule() {
  chain="$1"
  if [ "$chain" = input ]; then
    want="ip saddr $LAN accept $TAG"
  else
    want="ip daddr $LAN accept $TAG"
  fi
  "$NFT" -a list chain inet cloudflare-warp "$chain" 2>/dev/null | awk -v want="$want" '
    {
      line=$0
      sub(/[[:space:]]*# handle [0-9]+[[:space:]]*$/, "", line)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
      if (line == want) found=1
    }
    END {exit !found}'
}

while :; do
  routes="$("$IP" route show table "$TABLE" | awk -v lan="$LAN" '($1 == lan || $2 == lan)')"
  if [ -z "$routes" ]; then
    "$IP" route add "$LAN" via "$GW" dev "$DEV" table "$TABLE" proto "$PROTO" || true
  elif ! route_has_desired_owned "$routes"; then
    if route_has_proto "$routes"; then
      "$IP" route del "$LAN" proto "$PROTO" table "$TABLE" || true
    fi
  fi

  if "$NFT" list chain inet cloudflare-warp input >/dev/null 2>&1; then
    if ! has_tagged_rule input; then
      "$NFT" insert rule inet cloudflare-warp input ip saddr "$LAN" accept comment "ubuntu-work-lan-allow" || true
    fi
    if ! has_tagged_rule output; then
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
route_ready=0
for _ in $(seq 1 20); do
  if ! route_status="$(route_state)"; then
    exit 1
  fi
  if [ -z "$route_status" ]; then
    route_ready=1
    break
  fi
  if [ "$route_status" = "conflict" ]; then
    break
  fi
  sleep 0.5
done
if [ "$route_ready" -ne 1 ]; then
  printf ':: WARP table 65743 route invalid: %s\n' "${route_status:-missing}" >&2
  exit 1
fi
nft_verified=0
for _ in $(seq 1 20); do
  if tagged_grant_present input && tagged_grant_present output; then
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
      if ! tagged_grant_present input; then
        echo ":: tagged WARP input grant for 192.168.4.0/24 is missing" >&2
        exit 1
      fi
      if ! tagged_grant_present output; then
        echo ":: tagged WARP output grant for 192.168.4.0/24 is missing" >&2
        exit 1
      fi
      ;;
  esac
fi
systemctl is-active --quiet ubuntu-work-lan-allow.service
REMOTE
