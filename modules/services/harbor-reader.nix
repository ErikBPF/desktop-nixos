{config, ...}: let
  inherit (config) username;
in {
  flake.modules.nixos.harbor-reader = {
    config,
    lib,
    pkgs,
    ...
  }: let
    cfg = config.services.harborReader;
    sessionAuth = cfg.authPath != null && lib.hasPrefix "%t/" cfg.authPath;
    registry = "harbor.homelab.pastelariadev.com";
    secretPath = "secret/data/fleet/harbor/readers/${cfg.secretName}";
    userGroup =
      if cfg.user == null
      then null
      else config.users.users.${cfg.user}.group;
    destination =
      if cfg.format == "docker"
      then "/run/harbor-reader/config.json"
      else "/run/harbor-reader/registries.yaml";
    auth = ''{{ printf "%s:%s" .Data.data.HARBOR_READER_USERNAME .Data.data.HARBOR_READER_SECRET | base64Encode }}'';
    # k3s consumes the rendered file during boot, so it keeps the longer
    # window. Docker consumers only need it at pull time; bounding the wait
    # there keeps a broken credential from holding multi-user.target (and the
    # graphical session) for a minute.
    startupWait =
      if cfg.format == "k3s"
      then 60
      else 10;
    template =
      if cfg.format == "docker"
      then ''
        {{ with secret "${secretPath}" }}
        {"auths":{"${registry}":{"auth":"${auth}"}}}
        {{ end }}
      ''
      else ''
        {{ with secret "${secretPath}" }}
        mirrors:
          docker.io:
            endpoint:
              - "https://${registry}/v2/dockerhub"
              - "https://registry-1.docker.io"
        configs:
          "${registry}":
            auth:
              auth: "${auth}"
        {{ end }}
      '';
  in {
    options.services.harborReader = {
      enable = lib.mkEnableOption "a host-scoped pull-only Harbor credential";
      secretName = lib.mkOption {
        type = lib.types.str;
        default = config.networking.hostName;
        description = "Reader key under OpenBao fleet/harbor/readers/; defaults to the host name.";
      };
      address = lib.mkOption {
        type = lib.types.str;
        description = "OpenBao address reachable by this host.";
      };
      roleIdFile = lib.mkOption {
        type = lib.types.str;
        description = "AppRole role-id file outside the Nix store.";
      };
      secretIdFile = lib.mkOption {
        type = lib.types.str;
        description = "AppRole secret-id file outside the Nix store.";
      };
      format = lib.mkOption {
        type = lib.types.enum ["docker" "k3s"];
        description = "Runtime registry credential format.";
      };
      user = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "User that performs Docker-compatible pulls; null for root-owned k3s auth.";
      };
      authPath = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        description = "Docker-compatible auth symlink consumed by the runtime user.";
      };
    };

    config = lib.mkIf cfg.enable {
      assertions = [
        {
          assertion = !sessionAuth || cfg.user == username;
          message = "Harbor runtime links must belong to the Home Manager user";
        }
        {
          assertion = cfg.format == "k3s" || (cfg.user != null && cfg.authPath != null);
          message = "services.harborReader docker format requires user and authPath";
        }
        {
          assertion = cfg.format == "docker" || (cfg.user == null && cfg.authPath == null);
          message = "services.harborReader k3s format must remain root-owned";
        }
      ];

      systemd.services.harbor-reader = {
        description = "Render this host's Harbor pull credential from OpenBao";
        # Pull the unit in through tailscaled instead of multi-user.target: a
        # start job wanted by multi-user holds that target until it completes,
        # and waiting for a slow tailnet there delayed graphical.target.
        # Starting tailscaled does not make multi-user wait for its wants, so
        # harbor-reader can wait for the route without delaying the session.
        wantedBy = ["tailscaled.service"];
        # Serialize on the tailnet here, not in the boot target: the agent has a
        # reachable OpenBao only after the route exists, so this avoids the
        # failed-start loop without putting that wait in front of the login.
        after = ["network-online.target" "sops-nix.service" "tailscaled-autoconnect.service"];
        wants = ["network-online.target" "tailscaled-autoconnect.service"];
        path = [pkgs.bash];
        serviceConfig =
          {
            Restart = "on-failure";
            RestartSec = "10s";
            RuntimeDirectory = "harbor-reader";
            RuntimeDirectoryMode = "0700";
            RuntimeDirectoryPreserve = "restart";
            Environment = "HOME=/run/harbor-reader";
            NoNewPrivileges = true;
            PrivateTmp = true;
            ProtectHome = true;
            ProtectSystem = "strict";
            RestrictAddressFamilies = ["AF_INET" "AF_INET6" "AF_UNIX"];
            ExecStart = "${pkgs.openbao}/bin/bao agent -config=${pkgs.writeText "harbor-reader.hcl" ''
              pid_file = "/run/harbor-reader/agent.pid"
              vault { address = "${cfg.address}" }
              template_config { static_secret_render_interval = "5m" }
              auto_auth {
                method "approle" {
                  mount_path = "auth/approle"
                  config = {
                    role_id_file_path = "${cfg.roleIdFile}"
                    secret_id_file_path = "${cfg.secretIdFile}"
                    remove_secret_id_file_after_reading = false
                  }
                }
              }
              template {
                contents = ${builtins.toJSON template}
                destination = "${destination}"
                perms = "0400"
              }
            ''}";
            # k3s consumes the rendered file during boot, so keep its longer
            # window. Docker consumers only need it at pull time; bounding the
            # wait there keeps a broken credential from holding multi-user.target
            # (and the graphical session) for a minute.
            ExecStartPost = "${pkgs.bash}/bin/bash -c 'for _ in {1..${toString startupWait}}; do [[ -s ${destination} ]] && exit 0; ${pkgs.coreutils}/bin/sleep 1; done; exit 1'";
          }
          // lib.optionalAttrs (cfg.user != null) {
            User = cfg.user;
            Group = userGroup;
          };
      };

      # logind recreates the Podman runtime directory after system tmpfiles runs.
      home-manager.users.${username}.systemd.user.tmpfiles.rules = lib.optionals sessionAuth [
        "d ${builtins.dirOf cfg.authPath} 0700 - - - -"
        "L ${cfg.authPath} - - - - /run/harbor-reader/config.json"
      ];

      systemd.tmpfiles.rules = lib.optionals (cfg.authPath != null && !sessionAuth) [
        "d ${builtins.dirOf cfg.authPath} 0700 ${cfg.user} ${userGroup} -"
        "L+ ${cfg.authPath} - - - - /run/harbor-reader/config.json"
      ];
    };
  };
}
