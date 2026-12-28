{config, ...}: let
  m = config.flake.modules;
  inherit (config) username;
in {
  # Full non-GUI development tool set for ordinary Kepler. Endeavour is the
  # thin client; commands and editors run here. The recovery host keeps the
  # smaller shared kepler-development module for containment.
  flake.modules.nixos.kepler-devtools = {
    config,
    pkgs,
    ...
  }: let
    uid = toString config.users.users.${username}.uid;
  in {
    imports = [m.nixos.profile-erik];

    # Wait for the optional mount before OpenCode checks its directories.
    # A generated overrides.conf would shadow the user@ template's OOM settings.
    systemd.packages = [
      (pkgs.writeTextDir "lib/systemd/system/user@${uid}.service.d/opencode.conf" ''
        [Unit]
        Wants=fast.mount
        After=fast.mount
      '')
    ];
  };

  flake.modules.home.kepler-devtools = {
    config,
    lib,
    pkgs,
    ...
  }: let
    store = "/fast/agent/${config.home.username}/opencode/v2";
  in {
    homelab.desktopWorkspaces = {
      enable = false;
      backendDataRoot = store;
      homelabDirectory = "/fast/compute/${config.home.username}/Documents/erik/homelab";
      dataplatformDirectory = "/fast/compute/${config.home.username}/Documents/nstech/dataplatform";
    };

    # The migrated databases must already exist. Check the exact mount covering
    # each file so a missing pool or shadow mount cannot split history again.
    systemd.user.services = lib.genAttrs ["opencode-homelab" "opencode-dataplatform"] (name: let
      db = "${store}/${lib.removePrefix "opencode-" name}/opencode.db";
    in {
      Service.ExecStartPre = [
        "${pkgs.coreutils}/bin/test -f ${db}"
        "${pkgs.coreutils}/bin/test -s ${db}"
        ''${pkgs.runtimeShell} -c 'test "$(${pkgs.coreutils}/bin/realpath -e ${db})" = "${db}"' ''
        ''${pkgs.runtimeShell} -c 'test "$(${pkgs.util-linux}/bin/findmnt --target ${db} -nro TARGET,SOURCE,FSTYPE)" = "/fast fast-pool/data zfs"' ''
      ];
    });

    imports = [
      m.home.profile-erik
      m.home.deepseek-harness
      m.home.desktop-workspaces
    ];
  };
}
