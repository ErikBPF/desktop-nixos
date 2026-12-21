_: {
  flake.modules.nixos.dev-paths = {
    pkgs,
    lib,
    ...
  }: let
    scoped = package: name:
      pkgs.writeShellScriptBin name ''
        source ${./_project-gh.sh}
        project_github
        exec ${package}/bin/${name} "$@"
      '';
    gh = scoped pkgs.gh "gh";
    devenv = scoped pkgs.devenv "devenv";
  in {
    environment.systemPackages = map lib.hiPrio [gh devenv];
    environment.sessionVariables.PATH = "$PATH:$HOME/.local/bin:$HOME/.npm-packages/bin";
  };
}
