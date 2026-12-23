{
  config,
  self,
  ...
}: let
  inherit (config.flake.fleet) hosts;
  inherit (config) username;
  scheduler = "${hosts.orion.tailscaleIp}:10600";
in {
  flake.modules.nixos.sccache-dist = {
    config,
    lib,
    pkgs,
    ...
  }: let
    host = config.networking.hostName;
    client = host == "kepler";
    primary = host == "orion";
    file = self + "/secrets/sops/sccache-${host}.yaml";
    dist = pkgs.sccache.override {distributed = true;};
    token = config.sops.placeholder;
    clientEnv = ''
      export SCCACHE_CONF=${lib.escapeShellArg config.sops.templates.sccache-client.path}
    '';
    # cc-rs also recognizes an absolute RUSTC_WRAPPER named sccache.
    compiler = pkgs.writeShellApplication {
      name = "sccache";
      runtimeInputs = [pkgs.sccache pkgs.coreutils pkgs.nix pkgs.util-linux pkgs.gnutar pkgs.gzip pkgs.gnugrep];
      text = clientEnv + builtins.readFile ./_sccache-compiler.sh;
    };
    service = role: {
      wantedBy = ["multi-user.target"];
      after = ["tailscaled.service" "network-online.target"];
      startLimitIntervalSec = 0;
      environment.SCCACHE_NO_DAEMON = "1";
      serviceConfig = {
        ExecStart = "${dist}/bin/sccache-dist ${role} --config %d/config";
        LoadCredential = "config:${config.sops.templates."sccache-${role}".path}";
        Restart = "on-failure";
        RestartSec = 15;
        IPAddressDeny = "any";
        IPAddressAllow =
          ["localhost" hosts.kepler.tailscaleIp hosts.orion.tailscaleIp]
          ++ lib.optional (role == "scheduler") hosts.apollo.tailscaleIp;
      };
    };
  in {
    # Enroll each host independently, without shipping placeholder credentials.
    config = lib.mkIf (builtins.pathExists file) (lib.mkMerge [
      (lib.mkIf (client || primary) {
        sops.secrets.sccache-client-token.sopsFile = file;
      })
      (lib.mkIf client {
        environment.sessionVariables = {
          RUSTC_WRAPPER = lib.mkForce "${compiler}/bin/sccache";
          CARGO_BUILD_JOBS = "4";
          CARGO_INCREMENTAL = "0";
        };
        sops.templates.sccache-client = {
          owner = username;
          mode = "0400";
          content = ''
            [dist]
            scheduler_url = "http://${scheduler}"
            [dist.auth]
            type = "token"
            token = "${token.sccache-client-token}"
          '';
        };
        environment.systemPackages = [
          (pkgs.writeShellApplication {
            name = "cargo-offload";
            runtimeInputs = [pkgs.sccache pkgs.jq pkgs.coreutils];
            text =
              clientEnv
              + ''
                export SCCACHE_WEBDAV_ENDPOINT=${lib.escapeShellArg config.environment.sessionVariables.SCCACHE_WEBDAV_ENDPOINT}
                export OFFLOAD_WRAPPER=${compiler}/bin/sccache
              ''
              + builtins.readFile ./_cargo-offload.sh;
          })
        ];
      })
      (lib.mkIf primary {
        sops.secrets.sccache-signing-key.sopsFile = file;
        sops.templates.sccache-scheduler.restartUnits = ["sccache-scheduler.service"];
        sops.templates.sccache-scheduler.content = ''
          public_addr = "${scheduler}"
          [client_auth]
          type = "token"
          token = "${token.sccache-client-token}"
          [server_auth]
          type = "jwt_hs256"
          secret_key = "${token.sccache-signing-key}"
        '';
        systemd.services.sccache-scheduler = lib.recursiveUpdate (service "scheduler") {
          serviceConfig.DynamicUser = true;
        };
        networking.firewall.interfaces.tailscale0.allowedTCPPorts = [10600];
      })
      (lib.mkIf (!client) {
        sops.secrets.sccache-worker-jwt.sopsFile = file;
        sops.templates.sccache-server.restartUnits = ["sccache-worker.service"];
        sops.templates.sccache-server.content = ''
          public_addr = "${hosts.${host}.tailscaleIp}:10501"
          scheduler_url = "http://${scheduler}"
          cache_dir = "/var/cache/sccache-worker/cache"
          toolchain_cache_size = 4294967296
          [builder]
          type = "overlay"
          build_dir = "/var/cache/sccache-worker/build"
          bwrap_path = "${pkgs.bubblewrap}/bin/bwrap"
          [scheduler_auth]
          type = "jwt_token"
          token = "${token.sccache-worker-jwt}"
        '';
        systemd.services.sccache-worker = lib.recursiveUpdate (service "server") {
          serviceConfig = {
            # The overlay builder needs root. Keep toolchains and builds off root disks.
            TemporaryFileSystem = "/var/cache/sccache-worker:size=16G,mode=0700";
            CPUQuota =
              if primary
              then "1200%"
              else "1600%";
            MemoryMax =
              if primary
              then "48G"
              else "96G";
            Nice = 10;
          };
        };
        networking.firewall.interfaces.tailscale0.allowedTCPPorts = [10501];
      })
    ]);
  };
}
