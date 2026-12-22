_: {
  flake.modules.nixos.endeavour-ubuntu-work = {
    lib,
    pkgs,
    ...
  }: let
    address = "192.168.122.74";
    # Host source address for guest access; the guest allows 192.168.4.0/24
    # through its WARP firewall and overrides replies in WARP table 65743.
    accessAddress = "192.168.4.1";
    workProfile = "Brave-Browser-VM-Socks";
    mac = "52:54:00:3d:d6:e9";
    console = pkgs.writeShellApplication {
      name = "ubuntu-work-console";
      runtimeInputs = [pkgs.libvirt];
      text = ''
        exec virsh --connect qemu:///system console ubuntu-work
      '';
    };
    browser = pkgs.writeShellApplication {
      name = "ubuntu-work-browser";
      runtimeInputs = [pkgs.coreutils pkgs.iproute2 pkgs.libvirt pkgs.brave pkgs.systemd];
      text = ''
        VIRSH=virsh
        state="$($VIRSH --connect qemu:///system domstate ubuntu-work)"
        case "$state" in
          running) ;;
          "shut off") $VIRSH --connect qemu:///system start ubuntu-work ;;
          *)
            echo "ubuntu-work-browser: ubuntu-work is $state; expected running or shut off" >&2
            exit 1
            ;;
        esac

        SOCKS_UNIT=ubuntu-work-socks
        ready=0
        conflict_pid=""
        for _ in $(seq 1 50); do
          main_pid="$(systemctl --user show --property=MainPID --value "$SOCKS_UNIT" 2>/dev/null || true)"
          listener="$(ss -lntpH 'src 127.0.0.1 and sport = :1080' 2>/dev/null || true)"
          listener_pid=""
          if [[ "$listener" =~ pid=([0-9]+) ]]; then
            listener_pid="''${BASH_REMATCH[1]}"
          fi
          if [[ "$main_pid" =~ ^[1-9][0-9]*$ && "$listener_pid" == "$main_pid" ]]; then
            ready=1
            break
          fi
          if [[ -n "$listener_pid" && "$listener_pid" != "$main_pid" ]]; then
            conflict_pid="$listener_pid"
          fi
          sleep 0.2
        done
        if (( ready == 0 )); then
          if [[ -n "$conflict_pid" ]]; then
            echo "ubuntu-work-browser: 127.0.0.1:1080 is owned by pid $conflict_pid, not $SOCKS_UNIT" >&2
          else
            echo "ubuntu-work-browser: $SOCKS_UNIT did not bind 127.0.0.1:1080" >&2
          fi
          exit 1
        fi

        # Brave 1.100.62 ignores --force-webrtc-ip-handling-policy; both are
        # passed so the policy is enforced across Chromium spellings.
        exec brave \
          --user-data-dir="$HOME/.config/BraveSoftware/${workProfile}" \
          --proxy-server="socks5://127.0.0.1:1080" \
          --force-webrtc-ip-handling-policy=disable_non_proxied_udp \
          --webrtc-ip-handling-policy=disable_non_proxied_udp \
          --no-first-run \
          --no-default-browser-check \
          "$@"
      '';
    };
    browserDesktop = pkgs.makeDesktopItem {
      name = "ubuntu-work-browser";
      desktopName = "Work Browser";
      exec = "${browser}/bin/ubuntu-work-browser";
      icon = "brave-browser";
      categories = ["Network" "WebBrowser"];
    };
  in {
    # libvirt NAT needs IPv4 forwarding; boot-security defaults it off.
    boot.kernel.sysctl."net.ipv4.conf.all.forwarding" = lib.mkForce 1;

    environment.etc."libvirt/qemu/ubuntu-work.xml" = {
      source = ./ubuntu-work-domain.xml;
      mode = "0600";
    };
    environment.systemPackages = [console browser browserDesktop];

    # Fleet hosts jump to the work VM through this host; allow only local
    # forwarding to the guest sshd and rely on tailnet ACLs for origin.
    services.openssh.settings = {
      AllowTcpForwarding = lib.mkForce "local";
      PermitOpen = "192.168.122.74:22";
    };

    systemd.tmpfiles.rules = [
      "z /var/lib/libvirt/images/nstech-tools.iso 0600 root root - -"
    ];

    # Define persistent state, autostart the VM, and give the host a source
    # address allowed through the connected WARP firewall without interrupting
    # a running work VM.
    systemd.services.ubuntu-work-vm = {
      description = "Define Ubuntu work VM";
      wantedBy = ["multi-user.target"];
      after = ["libvirtd.service"];
      requires = ["libvirtd.service"];
      unitConfig.ConditionPathExists = "/var/lib/libvirt/images/ubuntu-work.qcow2";
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
      };
      script = ''
        VIRSH="${pkgs.libvirt}/bin/virsh"
        IP="${pkgs.iproute2}/bin/ip"
        DHCP_HOST="<host mac='${mac}' name='ubuntu-work' ip='${address}'/>"
        if ! $VIRSH net-update default modify ip-dhcp-host "$DHCP_HOST" --live --config 2>/dev/null; then
          $VIRSH net-update default add-last ip-dhcp-host "$DHCP_HOST" --live --config
        fi
        $IP addr replace ${accessAddress}/32 dev virbr0
        $IP route replace ${address}/32 dev virbr0 src ${accessAddress}
        $VIRSH define /etc/libvirt/qemu/ubuntu-work.xml
        $VIRSH autostart ubuntu-work
        VM_STATE="$($VIRSH domstate ubuntu-work)"
        case "$VM_STATE" in
          "shut off")
            $VIRSH start ubuntu-work
            ;;
          running|paused|"in shutdown"|pmsuspended)
            ;;
          *)
            echo "ubuntu-work-vm: unexpected VM state: $VM_STATE" >&2
            exit 1
            ;;
        esac
      '';
    };
  };
}
