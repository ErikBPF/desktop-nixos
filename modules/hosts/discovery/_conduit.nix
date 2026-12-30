{pkgs, ...}: let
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
    startLimitIntervalSec = 0;
    serviceConfig = {
      RuntimeDirectory = "romozinha-conduit";
      RuntimeDirectoryMode = "0700";
      RestartSec = "10s";
      ExecStartPre = ["${pkgs.python3}/bin/python3 -I ${./_conduit.py}"];
    };
  };

  # Vault Agent replaces files atomically. Rebind both credentials together.
  systemd.paths.romozinha-conduit-refresh = {
    wantedBy = ["multi-user.target"];
    pathConfig.PathChanged = [
      "/run/vault-agent/romozinha-conduit.token"
      "/run/vault-agent/hermes-agent.env"
    ];
  };
  systemd.services.romozinha-conduit-refresh = {
    # Reconcile both credentials before restarting the proxy. The agent is
    # recreated only when its own rendered environment differs from Docker.
    wants = ["romozina-credential.service"];
    after = ["romozina-credential.service"];
    serviceConfig = {
      Type = "oneshot";
      ExecStart = "${pkgs.systemd}/bin/systemctl --no-block try-restart docker-romozinha-conduit.service";
    };
  };
}
