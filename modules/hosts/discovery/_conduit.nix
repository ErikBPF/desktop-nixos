{
  pkgs,
  lib,
  ...
}: let
  refresh = "${pkgs.systemd}/bin/systemctl --no-block restart docker-romozinha-conduit.service";
  proxy = pkgs.dockerTools.buildLayeredImage {
    name = "romozinha-conduit";
    config = {
      User = "65532:65532";
      Cmd = ["${pkgs.nginx}/bin/nginx" "-p" "/tmp/" "-e" "stderr" "-g" "daemon off;" "-c" "/etc/conduit.conf"];
    };
  };
in {
  # SWAG owns TLS, phone and route allowlists. Only this gateway translates
  # the device credential into Hermes' shared API credential.
  virtualisation.oci-containers.containers.romozinha-conduit = {
    image = "romozinha-conduit:${proxy.imageTag}";
    imageFile = proxy;
    networks = ["homelab-net"];
    volumes = ["/run/romozinha-conduit/nginx.conf:/etc/conduit.conf:ro"];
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
    path = [pkgs.docker];
    startLimitIntervalSec = 0;
    serviceConfig = {
      RuntimeDirectory = "romozinha-conduit";
      RuntimeDirectoryMode = "0700";
      RestartSec = "10s";
      ExecStartPre = ["${pkgs.python3}/bin/python3 -I ${./_romozina.py} conduit"];
    };
  };

  # Rebind after every successful agent start, including retries after an
  # authorization outage. Device revocation runs independently of that gate.
  systemd.services.docker-hermes-agent.serviceConfig.ExecStartPost = lib.mkAfter [refresh];
  systemd.paths.romozinha-conduit-refresh = {
    wantedBy = ["multi-user.target"];
    pathConfig.PathChanged = "/run/vault-agent/romozinha-conduit.token";
  };
  systemd.services.romozinha-conduit-refresh.serviceConfig = {
    Type = "oneshot";
    ExecStart = refresh;
  };
}
