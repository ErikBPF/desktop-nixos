# nix eval --offline --impure --file tests/packages/check.nix
let
  fleet = builtins.getFlake (toString ../..);
  inherit (fleet.inputs.nixpkgs) lib legacyPackages;
  modules = (import ../../modules/packages/shared.nix {config.username = "test";}).flake.modules.nixos;
  packages = name: system:
    map lib.getName
    (modules.${name} {
      inherit lib;
      pkgs = legacyPackages.${system};
    }).environment.systemPackages;
  base = packages "packages-shared" "x86_64-linux";
  toolbox = packages "packages-toolbox" "x86_64-linux";
  indexCommand = lib.head fleet.nixosConfigurations.vanguard.config.home-manager.users.erik.systemd.user.services.nix-index-update.Service.ExecStart;
  checkHost = name: let
    c = fleet.nixosConfigurations.${name}.config;
    names = map lib.getName c.environment.systemPackages;
  in
    assert c.services.openssh.enable;
    assert (c.system.activationScripts ? distributeSopsKey) == (name != "archinaut-base");
    assert !(builtins.elem "minikube" names);
    assert name != "voyager" || builtins.elem "docker-compose" names; true;
in
  assert lib.all (scope: lib.hasInfix "--extra-scopes ${scope}" indexCommand) ["haskellPackages" "rPackages" "rocqPackages" "texlive.pkgs"];
  assert !(lib.hasInfix "coqPackages" indexCommand);
  assert lib.all checkHost ["archinaut" "archinaut-base" "voyager" "vanguard" "telstar"];
  assert lib.all (name: builtins.elem name base) ["git" "rsync" "sops" "just" "eza"];
  assert lib.all (name: !(builtins.elem name base) && builtins.elem name toolbox) ["gdb" "nixd" "ffmpeg" "terraform" "minikube" "kubectl"];
  assert !(builtins.elem "minikube" (packages "packages-toolbox" "aarch64-linux")); true
