{
  config,
  pkgs,
  lib,
  ...
}: let
  # Use SWAG's existing /config bind. Never create the checkout or its parents.
  socketDir = "${config.homelab.compose.composeDir}/config/swag/romozinha-socket";
  refresh = "${pkgs.systemd}/bin/systemctl --no-block restart docker-romozinha-conduit.service";
  proxy = pkgs.dockerTools.buildLayeredImage {
    name = "romozinha-conduit";
    config = {
      User = "1000:1000";
      Cmd = ["${pkgs.nginx}/bin/nginx" "-p" "/tmp/" "-e" "stderr" "-g" "daemon off;" "-c" "/etc/conduit.conf"];
    };
  };
in {
  # SWAG owns TLS, phone and route allowlists. Only this gateway translates
  # the device credential into the matching upstream credential.
  virtualisation.oci-containers.containers.romozinha-conduit = {
    image = "romozinha-conduit:${proxy.imageTag}";
    imageFile = proxy;
    networks = ["homelab-net"];
    volumes = [
      "/run/romozinha-conduit/nginx.conf:/etc/conduit.conf:ro"
      "${socketDir}:/run/mobile:rw"
    ];
    extraOptions = [
      "--read-only"
      "--cap-drop=ALL"
      "--security-opt=no-new-privileges"
      "--tmpfs=/tmp:rw,nosuid,noexec,nodev,size=64m"
    ];
  };

  systemd.services.docker-romozinha-conduit = {
    after = ["vault-agent.service" "docker-hermes-agent.service"];
    requires = ["vault-agent.service"];
    wants = ["docker-hermes-conduit.service"];
    path = [pkgs.docker];
    startLimitIntervalSec = 0;
    serviceConfig = {
      RuntimeDirectory = "romozinha-conduit";
      RuntimeDirectoryMode = "0700";
      RestartSec = "10s";
      ExecStartPre = [
        "${pkgs.util-linux}/bin/setpriv --reuid=1000 --regid=1000 --clear-groups ${pkgs.python3}/bin/python3 -I ${./_romozina.py} prepare-socket ${socketDir}"
        "${pkgs.python3}/bin/python3 -I ${./_romozina.py} conduit"
      ];
    };
  };

  # Rebind after every successful agent start, including retries after an
  # authorization outage. Device revocation runs independently of that gate.
  systemd.services.docker-hermes-agent.serviceConfig.ExecStartPost = lib.mkAfter [refresh];
  systemd.services.docker-hermes-conduit.serviceConfig.ExecStartPost = lib.mkAfter [refresh];
  systemd.paths.romozinha-conduit-refresh = {
    wantedBy = ["multi-user.target"];
    pathConfig.PathChanged = "/run/vault-agent/romozinha-conduit.token";
  };
  # PathChanged does not replay a rotation missed while the watcher was down.
  systemd.timers.romozinha-conduit-refresh = {
    wantedBy = ["timers.target"];
    timerConfig = {
      OnCalendar = "minutely";
      AccuracySec = "5s";
    };
  };
  systemd.services.romozinha-conduit-refresh.path = [pkgs.docker];
  systemd.services.romozinha-conduit-refresh.serviceConfig = {
    Type = "oneshot";
    ExecCondition = "${pkgs.python3}/bin/python3 -I ${./_romozina.py} phone-current";
    ExecStart = "${pkgs.systemd}/bin/systemctl --no-block try-restart docker-romozinha-conduit.service";
  };
}
