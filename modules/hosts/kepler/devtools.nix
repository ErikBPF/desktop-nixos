{config, ...}: let
  m = config.flake.modules;
in {
  # Full non-GUI development tool set for ordinary Kepler. Endeavour is the
  # thin client; commands and editors run here. The recovery host keeps the
  # smaller shared kepler-development module for containment.
  flake.modules.nixos.kepler-devtools = {config, ...}: {
    imports = [m.nixos.profile-erik];

    # OpenCode backend stores live on the local fast pool. The bind mount hides
    # the root-pool directory, which the 2026-11-30 migration left without
    # sessions. It was applied by hand then and vanished on the 2026-12-11
    # reboot, so both backends reopened empty databases. Declare it here.
    systemd.tmpfiles.rules = [
      "d /fast/agent 0700 erik users -"
      "d /fast/agent/erik 0700 erik users -"
      "d /fast/agent/erik/opencode 0700 erik users -"
      "d /fast/agent/erik/opencode/v2 0700 erik users -"
    ];

    fileSystems."${config.users.users.erik.home}/.local/share/opencode-v2-backends" = {
      device = "/fast/agent/erik/opencode/v2";
      fsType = "none";
      options = ["bind" "x-systemd.requires-mounts-for=/fast"];
    };
  };

  flake.modules.home.kepler-devtools = {config, ...}: {
    homelab.desktopWorkspaces = {
      enable = false;
      homelabDirectory = "/fast/compute/${config.home.username}/Documents/erik/homelab";
      dataplatformDirectory = "/fast/compute/${config.home.username}/Documents/nstech/dataplatform";
    };

    imports = [
      m.home.profile-erik
      m.home.deepseek-harness
      m.home.desktop-workspaces
    ];
  };
}
