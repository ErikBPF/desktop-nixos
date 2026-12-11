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
    # requires that unit. The parents stay root-owned so a user-owned directory
    # cannot redirect a privileged install; only the store itself is Erik's,
    # and the leaf is created once instead of being re-chowned every boot.
    systemd.services.kepler-agent-store-dirs = {
      description = "Create the Kepler agent session stores on the fast pool";
      unitConfig.DefaultDependencies = false;
      requires = ["fast.mount"];
      after = ["fast.mount"];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
      };
      script = let
        erik = config.users.users.erik;
      in ''
        install=${pkgs.coreutils}/bin/install
        "$install" -d -m 0755 -o root -g root /fast/agent
        "$install" -d -m 0755 -o root -g root /fast/agent/erik
        "$install" -d -m 0700 -o ${erik.name} -g ${erik.group} /fast/agent/erik/opencode
        if [ ! -e /fast/agent/erik/opencode/v2 ] && [ ! -L /fast/agent/erik/opencode/v2 ]; then
          "$install" -d -m 0700 -o ${erik.name} -g ${erik.group} /fast/agent/erik/opencode/v2
        fi
      '';
    };

    fileSystems."${config.users.users.erik.home}/.local/share/opencode-v2-backends" = {
      device = "/fast/agent/erik/opencode/v2";
      fsType = "none";
      options = [
        "bind"
        # A missing store must not block the host; the backends gate on it.
        "nofail"
        "x-systemd.requires-mounts-for=/fast"
        "x-systemd.requires=kepler-agent-store-dirs.service"
      ];
    };
  };

  flake.modules.home.kepler-devtools = {
    config,
    lib,
    pkgs,
    ...
  }: {
    homelab.desktopWorkspaces = {
      enable = false;
      homelabDirectory = "/fast/compute/${config.home.username}/Documents/erik/homelab";
      dataplatformDirectory = "/fast/compute/${config.home.username}/Documents/nstech/dataplatform";
    };

    # The bind mount has nofail so boot survives a missing fast pool. Without
    # this gate, the backends would open the root-pool databases and split the
    # session history again. Fail instead, and let Restart retry once the mount
    # appears.
    systemd.user.services = lib.genAttrs ["opencode-homelab" "opencode-dataplatform"] (_: {
      Service.ExecStartPre = "${pkgs.util-linux}/bin/mountpoint -q ${config.xdg.dataHome}/opencode-v2-backends";
    });

    imports = [
      m.home.profile-erik
      m.home.deepseek-harness
      m.home.desktop-workspaces
    ];
  };
}
