{config, ...}: {
  flake.modules.nixos.kepler-networking = {lib, ...}: {
    networking = {
      hostName = "kepler";

      # Headless server — no NetworkManager.
      networkmanager.enable = false;
      useDHCP = false;

      # Realtek r8169 NIC — confirmed via lspci on live ISO
      interfaces.enp5s0.useDHCP = true;

      firewall = {
        enable = true;
        checkReversePath = "loose";
        # IPFIX from the UDM LAN gateway only. extraInputRules is nftables-only;
        # kepler uses the iptables backend, so the chain and INPUT jump live in
        # extraCommands (same shape as apollo-qwen-litellm). extraCommands runs
        # before the final `-A INPUT -j nixos-fw`, so the jump sees new packets.
        # 2055 must NOT move to allowedUDPPorts: that would accept every source.
        extraCommands = ''
          iptables -N kepler-ipfix 2>/dev/null || true
          iptables -F kepler-ipfix
          iptables -A kepler-ipfix -s 192.168.10.1/32 -p udp -m udp --dport 2055 -j ACCEPT
          iptables -A kepler-ipfix -j REJECT --reject-with icmp-port-unreachable
          iptables -D INPUT -p udp -m udp --dport 2055 -j kepler-ipfix 2>/dev/null || true
          iptables -A INPUT -p udp -m udp --dport 2055 -j kepler-ipfix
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
  };
}
