# Evaluate the provisioned branch with synthetic placeholders outside the checkout.
let
  root = ../..;
  flake = builtins.getFlake (toString root);
  inherit (flake.inputs) nixpkgs sops-nix;
  fleet = builtins.fromJSON (builtins.readFile ../../fleet.json);
  cache = import ../../modules/services/sccache.nix {config = {inherit fleet;};};
  leaf = import ../../modules/services/sccache-dist.nix {
    self = builtins.getEnv "FIXTURE";
    config = {
      flake.fleet = fleet;
      username = "tester";
    };
  };
  render = host: let
    inherit (nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        sops-nix.nixosModules.sops
        leaf.flake.modules.nixos.sccache-dist
        cache.flake.modules.nixos.sccache-client
        {
          networking.hostName = host;
          users.users.tester.isNormalUser = true;
          programs.sccacheClient.enable = host == "kepler";
          system.stateVersion = "25.11";
        }
      ];
    }) config;
  in {
    defaults =
      builtins.intersectAttrs {
        RUSTC_WRAPPER = null;
        CARGO_BUILD_JOBS = null;
        CARGO_INCREMENTAL = null;
      }
      config.environment.sessionVariables;
    directPut = config.environment.sessionVariables.SCCACHE_WEBDAV_DISABLE_CREATE_DIR or null;
    templates = builtins.mapAttrs (_: t: t.content) config.sops.templates;
    ports = config.networking.firewall.interfaces.tailscale0.allowedTCPPorts or [];
    foreground = config.systemd.services.sccache-scheduler.environment.SCCACHE_NO_DAEMON or null;
    worker = config.systemd.services.sccache-worker.serviceConfig.TemporaryFileSystem or null;
    command = builtins.any (p: p.name == "cargo-offload") config.environment.systemPackages;
  };
in
  nixpkgs.lib.genAttrs ["kepler" "orion" "apollo"] render
