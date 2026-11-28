{config, ...}: {
  flake.modules.nixos.kepler-networking = {
    lib,
    pkgs,
    ...
  }: let
    # Single LAN NIC; the IPFIX accept rule is bound to it as well as to the
    # gateway source, so loose reverse-path checking cannot admit a spoofed
    # 192.168.10.1 packet arriving on a VM bridge.
    uplink = "enp5s0";
  in {
    networking = {
      hostName = "kepler";

      # Headless server — no NetworkManager.
      networkmanager.enable = false;
      useDHCP = false;

      # Realtek r8169 NIC — confirmed via lspci on live ISO
      interfaces.${uplink}.useDHCP = true;

      firewall = {
        enable = true;
        checkReversePath = "loose";
        # IPFIX from the UDM LAN gateway only. extraInputRules is nftables-only;
        # kepler uses the iptables backend, so the chain and INPUT jump live in
        # extraCommands (same shape as apollo-qwen-litellm).
        #
        # The accept matches both the gateway source and the LAN interface:
        # checkReversePath is "loose", so a source-only rule would admit a
        # packet carrying 192.168.10.1 that arrived on a VM bridge. The jump is
        # inserted at position 1 so no earlier INPUT accept can claim the
        # traffic. tailscaled re-inserts its ts-input chain at 1 on every
        # start; the ExecStartPost below puts this jump back in front of it.
        # 2055 must NOT move to allowedUDPPorts: that would accept every source.
        extraCommands = ''
          iptables -N kepler-ipfix 2>/dev/null || true
          iptables -F kepler-ipfix
          iptables -A kepler-ipfix -i ${uplink} -s 192.168.10.1/32 -p udp -m udp --dport 2055 -j ACCEPT
          iptables -A kepler-ipfix -j REJECT --reject-with icmp-port-unreachable
          iptables -D INPUT -p udp -m udp --dport 2055 -j kepler-ipfix 2>/dev/null || true
          iptables -I INPUT 1 -p udp -m udp --dport 2055 -j kepler-ipfix
        '';
        # The jump sits in INPUT, outside the chains the firewall module owns,
        # so switching to a generation without this module has to remove it.
        extraStopCommands = ''
          iptables -D INPUT -p udp -m udp --dport 2055 -j kepler-ipfix 2>/dev/null || true
          iptables -F kepler-ipfix 2>/dev/null || true
          iptables -X kepler-ipfix 2>/dev/null || true
        '';
        allowedTCPPorts = [
          22 # SSH (already open via openssh module, explicit for clarity)
          22000 # syncthing
          111 # rpcbind (required by NFS clients even with NFSv4)
          2049 # NFS
          4000 # rpc.statd (pinned)
          4001 # lockd (pinned)
          4002 # rpc.mountd (pinned)
          445 # Samba SMB (NetBIOS disabled — port 445 only)
          1514 # Wazuh agent events
          1515 # Wazuh agent enrollment
          8765 # reserved for the docs-search MCP; no server runs here yet
          9000 # faster-whisper OpenAI API (LiteLLM on discovery)
        ];
        allowedUDPPorts = [
          21027 # syncthing discovery
          111 # rpcbind UDP
          4000 # statd UDP
          4001 # lockd UDP
          5514 # UniFi SIEM syslog
        ];
      };
    };

    systemd.network.links."10-kepler-lan" = {
      matchConfig.PermanentMACAddress = config.flake.fleet.hosts.kepler.mac;
      linkConfig = {
        NamePolicy = "keep kernel database onboard slot path";
        AlternativeNamesPolicy = "database onboard slot path";
        MACAddressPolicy = "persistent";
        WakeOnLan = "magic";
      };
    };

    # Postgres exporter, Buzz, and local-only inference backends. Tailnet ACLs
    # still restrict which peers may initiate each connection.
    networking.firewall.interfaces.tailscale0.allowedTCPPorts = [9187 3000 8085 8087 8088 9000 9001 11560];

    # Tailscale client — no subnet routing needed (not the gateway host)
    services.tailscale = {
      useRoutingFeatures = lib.mkForce "client";
      extraSetFlags = lib.mkForce ["--accept-dns=true" "--accept-routes=false"];
    };

    # tailscaled inserts ts-input at INPUT position 1 on every start, which
    # would let a tailnet accept claim traffic aimed at the collector's LAN
    # address before kepler-ipfix checks source and interface. Re-insert the
    # jump after each start; on boot the firewall's extraCommands already
    # place it at position 1.
    systemd.services.tailscaled.serviceConfig.ExecStartPost = [
      "-${pkgs.iptables}/bin/iptables -w -D INPUT -p udp -m udp --dport 2055 -j kepler-ipfix"
      "${pkgs.iptables}/bin/iptables -w -I INPUT 1 -p udp -m udp --dport 2055 -j kepler-ipfix"
    ];
  };
}
