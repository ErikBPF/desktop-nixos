_: {
  flake.modules.nixos.endeavour-ubuntu-work = {pkgs, ...}: let
    address = "192.168.122.74";
    accessAddress = "192.168.4.1";
    workProfile = "Brave-Browser-VM-Socks";
    mac = "52:54:00:3d:d6:e9";
    viewer = pkgs.writeShellApplication {
      name = "ubuntu-work-view";
      runtimeInputs = [pkgs.virt-viewer];
      text = ''
        exec virt-viewer --connect qemu:///system --reconnect --auto-resize=always --attach ubuntu-work
      '';
    };
    browser = pkgs.writeShellApplication {
      name = "ubuntu-work-browser";
      runtimeInputs = [pkgs.coreutils pkgs.libvirt pkgs.brave];
      text = ''
        VIRSH=virsh
        if [[ "$($VIRSH --connect qemu:///system domstate ubuntu-work 2>/dev/null || true)" != "running" ]]; then
          $VIRSH --connect qemu:///system start ubuntu-work
        fi

        for _ in $(seq 1 50); do
          if (exec 3<>/dev/tcp/127.0.0.1/1080) 2>/dev/null; then
            exec 3>&-
            break
          fi
          sleep 0.2
        done

        exec brave \
          --user-data-dir="$HOME/.config/BraveSoftware/${workProfile}" \
          --proxy-server="socks5://127.0.0.1:1080" \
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
    environment.etc."libvirt/qemu/ubuntu-work.xml" = {
      source = ./ubuntu-work-domain.xml;
      mode = "0600";
    };
    environment.systemPackages = [viewer browser browserDesktop];
    programs.ssh.extraConfig = ''
      Host ubuntu-work
        HostName 192.168.122.74
        User erik
        Port 22
        ForwardAgent no
    '';
    systemd.tmpfiles.rules = [
      "z /var/lib/libvirt/images/nstech-tools.iso 0600 root root - -"
    ];

    # Define persistent state, autostart the VM, and give the host a source
    # address allowed through the guest WARP policy without interrupting a
    # running work VM.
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
        if ! $VIRSH domstate ubuntu-work 2>/dev/null | grep -q "running"; then
          $VIRSH start ubuntu-work
        fi
      '';
    };
  };
}
