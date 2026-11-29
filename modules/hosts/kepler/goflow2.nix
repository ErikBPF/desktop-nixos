{config, ...}: let
  keplerIp = config.fleet.hosts.kepler.ip;
in {
  flake.modules.nixos.kepler-goflow2 = {
    lib,
    pkgs,
    ...
  }: {
    # IPFIX v10 collector for the UDM LAN gateway. goflow2's `netflow://`
    # scheme decodes NetFlow v5/v9 and IPFIX v10; this deployment accepts
    # only the gateway source (enforced in kepler-networking's iptables chain).
    # Flow records are written as JSON lines so "which client opened this
    # flow" is answerable; the Prometheus counters come from the same process.
    # goflow2 opens the file itself with O_APPEND after systemd creates the
    # state directory. Rotation uses copy+truncate so the decoder keeps its
    # IPFIX template cache; a record appended during the copy window is lost,
    # which is why the archive is not a lossless audit trail.
    systemd.services.goflow2 = {
      description = "goflow2 IPFIX collector for the UDM LAN gateway";
      wantedBy = ["multi-user.target"];
      wants = ["network-online.target"];
      after = ["network-online.target"];

      serviceConfig = {
        ExecStart = lib.concatStringsSep " " [
          "${pkgs.goflow2}/bin/goflow2"
          "-listen=netflow://${keplerIp}:2055?workers=2&queue_size=50000"
          "-addr=127.0.0.1:8081"
          "-transport=file"
          "-transport.file=/var/lib/goflow2/flows.jsonl"
          "-format=json"
          "-loglevel=info"
        ];
        Restart = "always";
        RestartSec = 5;

        # Bounded footprint: one gateway's sampling rate is a trickle, but
        # the receiver queue and Go heap must never grow into the host budget.
        MemoryHigh = "192M";
        MemoryMax = "256M";
        CPUQuota = "50%";
        TasksMax = 64;
        LimitNOFILE = 4096;

        # The only writable path is the record directory; everything else
        # stays read-only.
        StateDirectory = "goflow2";
        DynamicUser = true;
        NoNewPrivileges = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        ProtectClock = true;
        ProtectHostname = true;
        ProtectProc = "invisible";
        ProcSubset = "pid";
        RestrictAddressFamilies = ["AF_INET" "AF_INET6" "AF_UNIX"];
        RestrictNamespaces = true;
        RestrictRealtime = true;
        RestrictSUIDSGID = true;
        LockPersonality = true;
        CapabilityBoundingSet = "";
        AmbientCapabilities = "";

        StandardOutput = "journal";
        StandardError = "journal";
        SyslogIdentifier = "goflow2";
      };
    };

    services.logrotate = {
      enable = true;
      settings.goflow2 = {
        files = ["/var/lib/goflow2/flows.jsonl"];
        frequency = "daily";
        rotate = 7;
        compress = true;
        missingok = true;
        # The module sets notifempty globally; override it so an idle day still
        # rotates and rotate=7 means seven days, not seven days with traffic.
        ifempty = true;
        copytruncate = true;
      };
    };
  };
}
