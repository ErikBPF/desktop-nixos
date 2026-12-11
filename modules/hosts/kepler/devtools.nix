{config, ...}: let
  m = config.flake.modules;
in {
  # Full non-GUI development tool set for ordinary Kepler. Endeavour is the
  # thin client; commands and editors run here. The recovery host keeps the
  # smaller shared kepler-development module for containment.
  flake.modules.nixos.kepler-devtools = {
    config,
    pkgs,
    ...
  }: {
    imports = [m.nixos.profile-erik];

    # OpenCode backend stores live on the local fast pool. The bind mount hides
    # the root-pool directory, which the 2026-11-30 migration left without
    # sessions. It was applied by hand then and vanished on the 2026-12-11
    # reboot, so both backends reopened empty databases. Declare it here.
    #
    # The source must exist before local-fs.target, and tmpfiles runs after it.
    # A oneshot ordered after /fast creates the directories, and the bind mount
    # requires that unit. A first boot on an empty fast pool then still mounts.
    systemd.services.kepler-agent-store-dirs = {
      description = "Create the Kepler agent session stores on the fast pool";
      unitConfig.DefaultDependencies = false;
      requires = ["fast.mount"];
      after = ["fast.mount"];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${pkgs.coreutils}/bin/install -d -m 0700 -o ${config.users.users.erik.name} -g ${config.users.users.erik.group} /fast/agent /fast/agent/erik /fast/agent/erik/opencode /fast/agent/erik/opencode/v2";
      };
    };

    fileSystems."${config.users.users.erik.home}/.local/share/opencode-v2-backends" = {
      device = "/fast/agent/erik/opencode/v2";
      fsType = "none";
      options =
        ["bind" "x-systemd.requires-mounts-for=/fast"]
        ++ ["x-systemd.requires=kepler-agent-store-dirs.service"];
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
