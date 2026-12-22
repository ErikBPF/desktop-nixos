import json
import re
from pathlib import Path


def read(path: str) -> str:
    if path == "justfile":
        return "\n".join(
            p.read_text()
            for p in [Path("justfile"), *sorted(Path("just").glob("*.just"))]
        )
    return Path(path).read_text()


def test_endeavour_moves_work_posture_into_the_vm():
    endeavour = read("modules/hosts/endeavour/default.nix")

    assert "m.nixos.work" not in endeavour
    assert "m.nixos.endeavour-ubuntu-work" in endeavour
    assert "cloudflare-warp" not in endeavour
    assert 'environment.etc."brave/policies/managed/cloudflare-access.json"' not in endeavour


def test_endeavour_owns_the_ubuntu_work_vm_definition():
    endeavour = read("modules/hosts/endeavour/default.nix")
    module = read("modules/hosts/endeavour/ubuntu-work.nix")

    assert "m.nixos.endeavour-ubuntu-work" in endeavour
    assert "flake.modules.nixos.endeavour-ubuntu-work" in module
    assert 'environment.etc."libvirt/qemu/ubuntu-work.xml"' in module
    assert "$VIRSH define /etc/libvirt/qemu/ubuntu-work.xml" in module
    assert "$VIRSH autostart ubuntu-work" in module
    assert "$VIRSH autostart --disable ubuntu-work" not in module
    assert 'accessAddress = "192.168.4.1";' in module
    assert 'boot.kernel.sysctl."net.ipv4.conf.all.forwarding" = lib.mkForce 1;' in module
    service = module.split("systemd.services.ubuntu-work-vm", 1)[1]
    assert "$IP addr replace ${accessAddress}/32 dev virbr0" in service
    assert "$IP route replace ${address}/32 dev virbr0 src ${accessAddress}" in service
    assert 'VM_STATE="$($VIRSH domstate ubuntu-work)"' in service
    assert 'case "$VM_STATE" in' in service
    assert '"shut off")' in service
    assert 'running|paused|"in shutdown"|pmsuspended)' in service
    assert "$VIRSH start ubuntu-work" in service
    assert "2>/dev/null | grep -q" not in service
    assert "$VIRSH destroy ubuntu-work" not in module
    assert "nstech-tools.iso 0600 root root" in module


def test_ubuntu_work_vm_preserves_identity_and_post_install_boot():
    domain = read("modules/hosts/endeavour/ubuntu-work-domain.xml")

    assert "<name>ubuntu-work</name>" in domain
    assert "5e9e7f25-eaa8-486c-ab59-d4ef89f19841" in domain
    assert "52:54:00:3d:d6:e9" in domain
    assert "pc-q35-11.0" in domain
    assert "name='secure-boot'" in domain
    assert "name='enrolled-keys'" in domain
    assert "version='2.0'" in domain
    assert "<boot dev='hd'/>" in domain
    assert "/var/lib/libvirt/images/ubuntu-work.qcow2" in domain
    assert "/var/lib/libvirt/images/nstech-tools.iso" in domain
    assert "<readonly/>" in domain
    assert "ubuntu-24.04.4-desktop-amd64.iso" not in domain


def test_ubuntu_work_vm_is_sized_as_an_always_available_browser():
    domain = read("modules/hosts/endeavour/ubuntu-work-domain.xml")

    assert "<memory unit='MiB'>8192</memory>" in domain
    assert "<vcpu placement='static'>4</vcpu>" in domain
    assert "<on_poweroff>restart</on_poweroff>" in domain
    assert "<on_crash>restart</on_crash>" in domain
    assert "<watchdog model='itco' action='reset'/>" in domain
    assert "<suspend-to-mem enabled='no'/>" in domain
    assert "<suspend-to-disk enabled='no'/>" in domain


def test_ubuntu_work_vm_has_stable_ssh_and_console_entrypoints():
    module = read("modules/hosts/endeavour/ubuntu-work.nix")

    assert "192.168.122.74" in module
    assert "52:54:00:3d:d6:e9" in module
    assert "$VIRSH net-update default add-last ip-dhcp-host" in module
    assert 'AllowTcpForwarding = lib.mkForce "local";' in module
    assert 'PermitOpen = "192.168.122.74:22";' in module
    assert 'name = "ubuntu-work-console";' in module
    assert "virsh --connect qemu:///system console ubuntu-work" in module
    assert "ubuntu-work-view" not in module
    assert "virt-viewer" not in module


def test_ubuntu_work_browser_opens_from_endeavour():
    module = read("modules/hosts/endeavour/ubuntu-work.nix")
    hyprland = read("modules/desktop/hyprland.nix")

    assert 'name = "ubuntu-work-browser";' in module
    assert 'workProfile = "Brave-Browser-VM-Socks";' in module
    assert "start ubuntu-work" in module
    assert "pkgs.brave" in module
    assert "pkgs.iproute2" in module
    assert "pkgs.systemd" in module
    assert '--user-data-dir="$HOME/.config/BraveSoftware/${workProfile}"' in module
    assert '--proxy-server="socks5://127.0.0.1:1080"' in module
    assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in module
    assert "--webrtc-ip-handling-policy=disable_non_proxied_udp" in module
    assert "127.0.0.1:1080" in module
    assert "SOCKS_UNIT=ubuntu-work-socks" in module
    assert "systemctl --user show --property=MainPID --value \"$SOCKS_UNIT\"" in module
    assert "ss -lntpH 'src 127.0.0.1 and sport = :1080'" in module
    assert "if (( ready == 0 )); then" in module
    assert "is owned by pid" in module
    assert "did not bind 127.0.0.1:1080" in module
    assert "expected running or shut off" in module
    assert "xpra seamless" not in module
    assert "virt-viewer" not in module
    assert "virt-viewer" not in hyprland
    assert 'desktopName = "Work Browser";' in module
    assert 'workspace = "8 silent";' not in hyprland
    assert 'workspace = "9 silent";' not in hyprland


def test_endeavour_autostarts_vm_socks_tunnel():
    endeavour = read("modules/hosts/endeavour/default.nix")

    assert "systemd.user.services.ubuntu-work-socks" in endeavour
    assert "ssh -N -D 127.0.0.1:1080" in endeavour
    assert 'Restart = "always";' in endeavour
    assert 'Install.WantedBy = ["default.target"];' in endeavour


def test_endeavour_shortcut_opens_vm_browser():
    endeavour = read("modules/hosts/endeavour/default.nix")

    assert '"SUPER + SHIFT + B"' in endeavour
    assert 'hl.dsp.exec_cmd("ubuntu-work-browser")' in endeavour


def test_ubuntu_work_vm_is_headless_with_guest_agent():
    domain = read("modules/hosts/endeavour/ubuntu-work-domain.xml")

    for element in ["<graphics", "<video", "<sound", "<audio", "<input", "<redirdev", "spicevmc"]:
        assert element not in domain
    assert "<serial type='pty'/>" in domain
    assert "<console type='pty'/>" in domain
    assert "name='org.qemu.guest_agent.0'" in domain


def test_ubuntu_work_has_no_physical_webcam_passthrough():
    domain = read("modules/hosts/endeavour/ubuntu-work-domain.xml")

    assert "<hostdev mode='subsystem' type='usb' managed='yes'>" not in domain
    assert "<vendor id='0x046d'/>" not in domain
    assert "<product id='0x085b'/>" not in domain


def test_ubuntu_work_guest_uses_a_locked_nix_package_profile():
    flake_path = Path("profiles/ubuntu-work/flake.nix")
    lock_path = Path("profiles/ubuntu-work/flake.lock")

    assert flake_path.exists()
    assert lock_path.exists()

    profile = flake_path.read_text()
    lock = json.loads(lock_path.read_text())

    assert "pkgs.buildEnv" in profile
    for package in ["openssh", "tmux", "git", "curl", "jq", "ripgrep", "rsync", "sqlite", "netcat-openbsd"]:
        assert package in profile
    assert "xclip" not in profile
    assert "xpra" not in profile.lower()
    assert "Xvfb" not in profile
    assert 'exec /usr/bin/brave-browser-stable "$@"' in profile
    assert 'writeShellScriptBin "work-browser"' in profile
    assert "pkill -TERM" not in profile
    assert "${pkgs.brave}" not in profile
    for apt_owned in ["microsoft-edge", "cloudflare-warp", "ampagent", "ds-agent"]:
        assert apt_owned not in profile
    assert "nixpkgs" in lock["nodes"]
    assert "rev" in lock["nodes"]["nixpkgs"]["locked"]


def test_ubuntu_work_profile_generates_browser_and_ssh_policy():
    profile = read("profiles/ubuntu-work/flake.nix")

    assert 'writeShellScriptBin "work-browser"' in profile
    assert "pkgs.makeDesktopItem" in profile
    assert 'name = "work-browser";' in profile
    assert 'writeTextDir "share/ubuntu-work/sshd_config"' in profile
    assert "PasswordAuthentication no" in profile
    assert "PubkeyAuthentication yes" in profile
    assert "PermitRootLogin no" in profile
    assert "X11Forwarding no" in profile
    assert "AllowUsers erik" in profile


def test_ubuntu_work_guest_profile_has_one_deploy_entrypoint():
    deploy_path = Path("scripts/deploy-ubuntu-work-profile.sh")

    assert deploy_path.exists()
    assert deploy_path.stat().st_mode & 0o111

    deploy = deploy_path.read_text()
    justfile = read("justfile")

    assert "nix-bin nix-setup-systemd" in deploy
    assert "qemu-guest-agent" in deploy
    assert "usermod -aG nix-users" in deploy
    assert "systemctl enable --now nix-daemon.service" in deploy
    assert "systemctl enable --now nix-daemon.socket" not in deploy
    assert "nix-profile-daemon.sh /etc/profile.d/nix.sh" in deploy
    assert "rsync" in deploy
    assert 'build --profile "$HOME/.nix-profile" .#default' in deploy
    assert 'rm -f "$HOME/.config/autostart/brave-browser.desktop"' in deploy
    assert '"$repo_root/config/keyboard/us_qwerty-fr"' in deploy
    assert "/usr/share/X11/xkb/symbols/qwerty-fr" in deploy
    assert '/etc/ssh/sshd_config.d/90-nix-work.conf' in deploy
    assert "/usr/sbin/sshd -t" in deploy
    assert "systemctl reload ssh" in deploy
    assert '"$HOME/.nix-profile/bin/work-browser" --version' in deploy
    assert '"$HOME/.nix-profile/bin/brave" --version' not in deploy
    assert "apt-get purge -y" in deploy
    assert "xpra.sources" in deploy
    assert "curl |" not in deploy
    assert "scripts/deploy-ubuntu-work-profile.sh" in justfile


def test_ubuntu_work_guest_allows_lan_host_access_through_warp_firewall():
    import subprocess

    deploy = read("scripts/deploy-ubuntu-work-profile.sh")

    assert "ubuntu-work-lan-allow.service" in deploy
    assert 'LAN=192.168.4.0/24' in deploy
    assert "TABLE=65743" in deploy
    assert "PROTO=197" in deploy
    assert 'route add "$LAN" via "$GW" dev "$DEV" table "$TABLE" proto "$PROTO"' in deploy
    assert 'ip saddr "$LAN" accept' in deploy
    assert 'ip daddr "$LAN" accept' in deploy
    assert "systemctl enable --now ubuntu-work-lan-allow.service" in deploy
    assert 'TAG=\'comment "ubuntu-work-lan-allow"\'' in deploy
    assert 'comment "ubuntu-work-lan-allow"' in deploy
    assert '-v gw="192.168.122.1" -v dev="enp1s0" -v proto="197"' in deploy
    assert 'if ($i == "via" && $(i + 1) == gw) via=1' in deploy
    assert 'if ($i == "dev" && $(i + 1) == dev) devok=1' in deploy
    assert 'if (via && devok && !badproto) ok=1' in deploy
    assert "FIB table does not exist" in deploy
    assert "route_has_desired_owned" in deploy
    assert "route_has_proto" in deploy
    assert "has_tagged_grant" in deploy
    assert "tagged_grant_present" in deploy
    assert "if (line == want) found=1" in deploy
    assert "if [[ \"$preflight_route\" == \"conflict\" ]]" in deploy
    assert deploy.index("if [[ \"$preflight_route\" == \"conflict\" ]]") < deploy.index(
        "systemctl enable --now ubuntu-work-lan-allow.service"
    )
    assert deploy.index("if [[ \"$preflight_route\" == \"conflict\" ]]") < deploy.index(
        "sudo tee /usr/local/sbin/ubuntu-work-lan-allow"
    )
    assert "WARP table 65743 route conflict before activation; refusing deploy" in deploy
    assert "WARP table 65743 route invalid" in deploy
    assert 'ip saddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow"' in deploy
    assert 'ip daddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow"' in deploy
    assert "Status update: (Disconnected|Unable)" in deploy
    assert "deferred 192.168.4.0/24 nft rule checks" in deploy
    assert "($1 == lan || $2 == lan)" in deploy
    marker = (
        'printf \'%s\\n\' "$output" | awk -v lan="192.168.4.0/24" '
        '-v gw="192.168.122.1" -v dev="enp1s0" -v proto="197" \'\n'
    )
    start = deploy.index(marker) + len(marker)
    end = deploy.index("\n    }'", start) + len("\n    }")
    route_program = deploy[start:end]
    for routes, expected in [
        ("192.168.4.0/24 via 192.168.122.1 dev enp1s0 proto 197", ""),
        ("blackhole 192.168.4.0/24 proto static", "conflict"),
        ("192.168.4.0/24 via 192.168.122.1 dev enp1s0.10 proto 197", "conflict"),
        ("192.168.4.0/24 via 192.168.122.1 dev enp1s0 proto static", "conflict"),
    ]:
        result = subprocess.run(
            ["awk", "-v", "lan=192.168.4.0/24", "-v", "gw=192.168.122.1",
             "-v", "dev=enp1s0", "-v", "proto=197", route_program],
            input=routes + "\n",
            text=True,
            capture_output=True,
            check=True,
        )
        assert result.stdout.strip() == expected


def test_ubuntu_work_guest_migrates_legacy_lan_access_explicitly():
    path = Path("scripts/migrate-ubuntu-work-lan-allow.sh")
    justfile = read("justfile")

    assert path.exists()
    assert path.stat().st_mode & 0o111
    script = path.read_text()
    assert "tagged WARP grants missing; deploy ubuntu-work-profile before migrating" in script
    assert "classify_route" in script
    assert 'ip route replace "$LAN" via "$GW" dev "$DEV" table "$TABLE" proto "$PROTO"' in script
    assert 'ip route add "$LAN" via "$GW" dev "$DEV" table "$TABLE" proto "$PROTO"' in script
    assert '[[ "$line" == "$LAN via $GW dev $DEV proto $PROTO" ]]' in script
    assert '[[ "$line" == "$LAN via $GW dev $DEV" ]]' in script
    assert "multiple routes exist for $LAN; refusing migration" in script
    assert "ambiguous or foreign route exists for $LAN; refusing migration" in script
    assert "legacy untagged WARP $chain grant remains" in script
    assert 'if (line == legacy) print $NF' in script
    assert "if (line == want) found=1" in script
    assert "($1 == lan || $2 == lan)" in script
    assert "migrate-ubuntu-work-lan-allow:" in justfile
    assert "scripts/migrate-ubuntu-work-lan-allow.sh" in justfile


def test_ubuntu_work_guest_lan_exception_has_rollback():
    import os
    import shutil
    import subprocess
    import tempfile

    wrapper_path = Path("scripts/rollback-ubuntu-work-lan-allow.sh")
    guest_path = Path("scripts/rollback-ubuntu-work-lan-allow-guest.sh")
    path = guest_path
    justfile = read("justfile")

    assert wrapper_path.exists()
    assert wrapper_path.stat().st_mode & 0o111
    wrapper = wrapper_path.read_text()
    assert 'script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"' in wrapper
    assert 'rollback-ubuntu-work-lan-allow-guest.sh' in wrapper
    assert path.exists()
    assert path.stat().st_mode & 0o111
    script = path.read_text()
    assert "ubuntu-work-lan-allow.service" in script
    assert "systemctl disable --now ubuntu-work-lan-allow.service" in script
    assert 'HELPER_PATH="${UBUNTU_WORK_HELPER:-/usr/local/sbin/ubuntu-work-lan-allow}"' in script
    assert 'ROLLBACK_PATH="${UBUNTU_WORK_ROLLBACK:-/usr/local/sbin/ubuntu-work-rollback-lan-allow}"' in script
    assert 'UNIT_PATH="${UBUNTU_WORK_UNIT:-/etc/systemd/system/ubuntu-work-lan-allow.service}"' in script
    assert 'sudo rm -f "$UNIT_PATH" "$HELPER_PATH"' in script
    assert 'sudo rm -f "$ROLLBACK_PATH"' in script
    assert 'test ! -e "$ROLLBACK_PATH"' in script
    deploy = read("scripts/deploy-ubuntu-work-profile.sh")
    assert "ubuntu-work-rollback-lan-allow" in deploy
    assert deploy.index("/usr/local/sbin/ubuntu-work-rollback-lan-allow") < deploy.index(
        "systemctl enable --now ubuntu-work-lan-allow.service"
    )
    assert "PROTO=197" in script
    assert 'ip route del "$LAN" proto "$PROTO" table 65743' in script
    assert "nft delete rule inet cloudflare-warp" in script
    assert 'TAG=\'comment "ubuntu-work-lan-allow"\'' in script
    assert "nft_chain_output" in script
    assert "ip_table_output" in script
    assert "FIB table does not exist" in script
    assert '"No such file or directory"' in script
    assert "tagged_handles" in script
    assert "legacy_grants" in script
    assert 'if (line == legacy) print $NF' in script
    assert 'if (pt) owned=1' in script
    assert 'else if (!hasproto && via && devok) ambiguous=1' in script
    assert "($1 == lan || $2 == lan)" in script
    assert "helper route for 192.168.4.0/24 is still present" in script
    assert "unmarked legacy route for 192.168.4.0/24 is still present" in script
    assert 'echo "rollback: WARP $chain grant for 192.168.4.0/24 is still present" >&2' in script
    assert "legacy untagged WARP $chain grant remains" in script
    assert "rollback-ubuntu-work-lan-allow:" in justfile
    assert "scripts/rollback-ubuntu-work-lan-allow.sh" in justfile
    assert 'client_ip="$(ssh_client_ip)"' in script
    assert 'local ssh_connection="${SSH_CONNECTION:-}"' in script
    assert 'if [[ "$client_ip" == 192.168.4.* ]]' not in script
    assert 'if [[ "$client_ip" != 192.168.4.* ]]' in script
    assert "refusing LAN-sourced SSH ($client_ip) while WARP is connected" in script
    assert "while the WARP firewall is loaded; use an independent management path" in script
    assert "ubuntu-work-console" in script
    assert 'if [[ "${BASH_SOURCE[0]:-$0}" == "${0}" ]]' in script

    tagged = subprocess.run(
        ["awk", "-v", 'needle=ip saddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow"', r'''
          {
            line=$0
            sub(/[[:space:]]*# handle [0-9]+[[:space:]]*$/, "", line)
            gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
            if (line == needle) print $NF
          }'''],
        input='\t\tiifname "enp1s0" ip saddr 192.168.4.0/24 accept # handle 12\n'
              '\t\ttcp dport 443 ip saddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow" # handle 55\n'
              '\t\tip saddr 192.168.4.0/24 accept # handle 7\n'
              '\t\tip saddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow" # handle 69\n',
        text=True,
        capture_output=True,
        check=True,
    )
    assert tagged.stdout.split() == ["69"]
    legacy = subprocess.run(
        ["awk", "-v", "legacy=ip saddr 192.168.4.0/24 accept", r'''
          {
            line=$0
            sub(/[[:space:]]*# handle [0-9]+[[:space:]]*$/, "", line)
            gsub(/^[[:space:]]+|[[:space:]]+$/, "", line)
            if (line == legacy) print $NF
          }'''],
        input='\t\tiifname "enp1s0" ip saddr 192.168.4.0/24 accept # handle 12\n'
              '\t\tip saddr 192.168.4.0/24 accept # handle 7\n'
              '\t\tip saddr 192.168.4.0/24 accept comment "ubuntu-work-lan-allow" # handle 69\n',
        text=True,
        capture_output=True,
        check=True,
    )
    assert legacy.stdout.split() == ["7"]

    bash = shutil.which("bash")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        fake_warp = bin_dir / "warp-cli"
        fake_warp.write_text("#!/bin/sh\necho 'Status update: Connected'\n")
        fake_warp.chmod(0o755)
        fake_systemctl = bin_dir / "systemctl"
        fake_systemctl.write_text(
            "#!/bin/sh\ncase \"$1\" in is-enabled|is-active) exit 1;; *) exit 0;; esac\n"
        )
        fake_systemctl.chmod(0o755)
        fake_sudo = bin_dir / "sudo"
        fake_sudo.write_text(
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            "  rm) shift; exec rm \"$@\" ;;\n"
            "  /usr/sbin/nft|/usr/sbin/ip) exit 0 ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n"
        )
        fake_sudo.chmod(0o755)

        connected = subprocess.run(
            [bash, "-c", f'source "{guest_path}"; guard_ssh_source'],
            text=True,
            capture_output=True,
            env=dict(
                os.environ,
                PATH=f"{bin_dir}:{os.environ['PATH']}",
                SSH_CONNECTION="192.168.4.1 50000 192.168.122.74 22",
            ),
        )
        assert connected.returncode != 0
        assert "refusing LAN-sourced SSH" in connected.stderr

        streamed = subprocess.run(
            [bash, "-s"],
            input=guest_path.read_text(),
            text=True,
            capture_output=True,
            env=dict(
                os.environ,
                PATH=f"{bin_dir}:{os.environ['PATH']}",
                SSH_CONNECTION="192.168.4.1 50000 192.168.122.74 22",
            ),
        )
        assert streamed.returncode != 0
        assert "refusing LAN-sourced SSH" in streamed.stderr

        helper_file = tmp_path / "ubuntu-work-lan-allow"
        rollback_file = tmp_path / "ubuntu-work-rollback-lan-allow"
        unit_file = tmp_path / "ubuntu-work-lan-allow.service"
        for file in (helper_file, rollback_file, unit_file):
            file.write_text("fixture\n")
        console_env = dict(
            os.environ,
            PATH=f"{bin_dir}:{os.environ['PATH']}",
            UBUNTU_WORK_HELPER=str(helper_file),
            UBUNTU_WORK_ROLLBACK=str(rollback_file),
            UBUNTU_WORK_UNIT=str(unit_file),
        )
        console_env.pop("SSH_CONNECTION", None)
        console_run = subprocess.run(
            [bash, str(guest_path)],
            text=True,
            capture_output=True,
            env=console_env,
        )
        assert console_run.returncode == 0, console_run.stderr
        assert not helper_file.exists()
        assert not rollback_file.exists()
        assert not unit_file.exists()


def test_ubuntu_work_warp_connect_is_scoped_to_the_vm():
    justfile = read("justfile")

    assert "ubuntu-work-warp-connect:" in justfile
    assert "erik@192.168.122.74 'warp-cli --accept-tos connect'" in justfile


def test_ubuntu_work_console_has_a_direct_just_entrypoint():
    justfile = read("justfile")

    assert "ubuntu-work-define:" in justfile
    assert "virsh --connect qemu:///system define modules/hosts/endeavour/ubuntu-work-domain.xml" in justfile
    assert "ubuntu-work-console:" in justfile
    assert "virsh --connect qemu:///system console ubuntu-work" in justfile
    assert "ubuntu-work-view:" not in justfile
    assert "virt-viewer --connect" not in justfile


def test_brave_migration_copies_requested_browser_state_and_enables_dark_mode():
    migration_path = Path("scripts/sync-ubuntu-work-brave-settings.sh")

    assert migration_path.exists()
    assert migration_path.stat().st_mode & 0o111

    migration = migration_path.read_text()
    justfile = read("justfile")

    assert 'source_profile="$HOME/.config/BraveSoftware/Brave-Browser/Default"' in migration
    assert '"$source_profile/Bookmarks"' in migration
    assert '"$source_profile/History"' in migration
    assert "PRAGMA quick_check" in migration
    assert '"$HOME/.nix-profile/bin/sqlite3" "$incoming/History"' in migration
    assert "ExtensionInstallForcelist" in migration
    assert "https://clients2.google.com/service/update2/crx" in migration
    assert "curl --fail --location --silent --output /dev/null" in migration
    assert "/etc/brave/policies/managed/90-user-extensions.json" in migration
    assert 'rsync --archive "$incoming/Extensions/" "$profile/Extensions/"' not in migration
    assert 'find "$profile" -maxdepth 1 -name History-journal -delete' in migration
    assert "browser_dir=Brave-Browser" in migration
    assert "Brave-Browser-Xpra" not in migration
    assert 'profile="$HOME/.config/BraveSoftware/$browser_dir/Default"' in migration
    assert "bookmark_bar" in migration
    assert "always_show_bookmark_bar_on_ntp" in migration
    assert "enable_window_closing_confirm" in migration
    assert "color_scheme2: 2" in migration
    assert "color-scheme prefer-dark" in migration
    assert "gtk-theme Yaru-dark" in migration
    assert 'jq empty "$incoming/Preferences.new"' in migration
    assert 'jq -e empty "$incoming/Preferences.new"' not in migration
    for private_state in [
        "Cookies",
        "Login Data",
        "Local State",
        "Secure Preferences",
        '"$source_profile/Extensions/"',
        "Local Extension Settings",
        "Sync Extension Settings",
    ]:
        assert private_state not in migration
    assert "sync-ubuntu-work-brave-settings:" in justfile
    assert "scripts/sync-ubuntu-work-brave-settings.sh" in justfile
