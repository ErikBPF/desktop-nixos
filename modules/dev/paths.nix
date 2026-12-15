_: {
  flake.modules.nixos.dev-paths = {
    pkgs,
    lib,
    ...
  }: let
    scoped = package: name:
      pkgs.writeShellScriptBin name ''
        source ${./_project-gh.sh}
        project_github "$(pwd -P)"
        exec ${package}/bin/${name} "$@"
      '';
    gh = scoped pkgs.gh "gh";
    devenv = scoped pkgs.devenv "devenv";
    languagePaths = [
      "${pkgs.dotnet-sdk_10}/bin"
      "$HOME/go/bin"
      "${pkgs.go}/bin"
      "$HOME/.local/bin"
      "${pkgs.jdk}/bin"
      "${pkgs.gradle}/bin"
      "${pkgs.maven}/bin"
      "${pkgs.nodejs_24}/bin"
      "$HOME/.npm-packages/bin"
    ];
    devToolPaths = [
      "${gh}/bin"
      "${pkgs.git}/bin"
      "${pkgs.vim}/bin"
      "${pkgs.alejandra}/bin"
      "${pkgs.nil}/bin"
      "${pkgs.nixd}/bin"
      "${pkgs.nixfmt}/bin"
    ];
    allPaths = languagePaths ++ devToolPaths;
    concatenatedPath = builtins.concatStringsSep ":" allPaths;
  in {
    environment.systemPackages = map lib.hiPrio [gh devenv];
    environment.sessionVariables.PATH = "${concatenatedPath}:$PATH";
  };
}
