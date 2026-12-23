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
    # Collector address, used to scope the raw drops to this host only.
    keplerIp = config.fleet.hosts.kepler.ip;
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
        # packet carrying 192.168.10.1 that arrived on a VM bridge.
        # 2055 must NOT move to allowedUDPPorts: that would accept every source.
        # Two layers, both deterministic:
        #  - raw PREROUTING drops any IPFIX packet that is not from the gateway
        #    on the LAN interface. raw runs before every filter accept, so
        #    tailscaled's ts-input, apollo-style jumps or a future accept cannot
        #    let foreign records reach the collector, whatever the order.
        #  - filter INPUT accepts the surviving gateway traffic so it is not
        #    caught by nixos-fw's default reject. Both layers match the
        #    collector address, so no other local address is affected.
        #
        # Reload uses check-then-insert: an existing drop stays active while
        # the new rule is evaluated, so no packet slips through a gap. Teardown
        # deletes both; see extraStopCommands.
        extraCommands = ''
          iptables -D INPUT -p udp -m udp -d ${keplerIp} --dport 2055 -j kepler-ipfix 2>/dev/null || true
          iptables -F kepler-ipfix 2>/dev/null || true
          iptables -X kepler-ipfix 2>/dev/null || true
          iptables -N kepler-ipfix
          iptables -A kepler-ipfix -i ${uplink} -s 192.168.10.1/32 -p udp -m udp --dport 2055 -j ACCEPT
          iptables -A kepler-ipfix -j REJECT --reject-with icmp-port-unreachable
          iptables -A INPUT -p udp -m udp -d ${keplerIp} --dport 2055 -j kepler-ipfix
          iptables -t raw -C PREROUTING -p udp -m udp -d ${keplerIp} --dport 2055 ! -s 192.168.10.1/32 -j DROP 2>/dev/null \
            || iptables -t raw -I PREROUTING 1 -p udp -m udp -d ${keplerIp} --dport 2055 ! -s 192.168.10.1/32 -j DROP
          iptables -t raw -C PREROUTING -p udp -m udp -d ${keplerIp} --dport 2055 ! -i ${uplink} -j DROP 2>/dev/null \
            || iptables -t raw -I PREROUTING 1 -p udp -m udp -d ${keplerIp} --dport 2055 ! -i ${uplink} -j DROP
        '';
        # The jump sits in INPUT, outside the chains the firewall module owns,
        # so switching to a generation without this module has to remove it.
        extraStopCommands = ''
          iptables -t raw -D PREROUTING -p udp -m udp -d ${keplerIp} --dport 2055 ! -s 192.168.10.1/32 -j DROP 2>/dev/null || true
          iptables -t raw -D PREROUTING -p udp -m udp -d ${keplerIp} --dport 2055 ! -i ${uplink} -j DROP 2>/dev/null || true
          iptables -D INPUT -p udp -m udp -d ${keplerIp} --dport 2055 -j kepler-ipfix 2>/dev/null || true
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
        interfaces.${uplink}.allowedUDPPorts = [5514]; # UniFi SIEM syslog
        allowedUDPPorts = [
          21027 # syncthing discovery
          111 # rpcbind UDP
          4000 # statd UDP
          4001 # lockd UDP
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

    # Postgres exporter and local-only inference backends. Tailnet ACLs
    # still restrict which peers may initiate each connection.
    networking.firewall.interfaces.tailscale0.allowedTCPPorts = [9187 8085 8087 8088 9000 9001 11560];

    # Tailscale client — no subnet routing needed (not the gateway host)
    services.tailscale = {
      useRoutingFeatures = lib.mkForce "client";
      extraSetFlags = lib.mkForce ["--accept-dns=true" "--accept-routes=false"];
    };
  };
}
