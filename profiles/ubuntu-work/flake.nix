{
  description = "Pinned Nix profile for the Ubuntu work machine";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = {nixpkgs, ...}: let
    system = "x86_64-linux";
    pkgs = import nixpkgs {inherit system;};
    workBrowser = pkgs.writeShellScriptBin "work-browser" ''
      exec /usr/bin/brave-browser-stable "$@"
    '';
    workBrowserDesktop = pkgs.makeDesktopItem {
      name = "work-browser";
      desktopName = "Work Browser";
      exec = "${workBrowser}/bin/work-browser %U";
      icon = "brave-browser";
      categories = ["Network" "WebBrowser"];
      startupNotify = true;
    };
    sshdPolicy = pkgs.writeTextDir "share/ubuntu-work/sshd_config" ''
      PasswordAuthentication no
      PubkeyAuthentication yes
      PermitRootLogin no
      X11Forwarding no
      AllowUsers erik
    '';
  in {
    packages.${system}.default = pkgs.buildEnv {
      name = "ubuntu-work-profile";
      paths = with pkgs;
        [
          openssh
          tmux
          git
          curl
          jq
          ripgrep
          rsync
          sqlite
          netcat-openbsd
        ]
        ++ [
          workBrowser
          workBrowserDesktop
          sshdPolicy
        ];
    };
  };
}
