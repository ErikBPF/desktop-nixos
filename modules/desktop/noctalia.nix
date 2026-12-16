{config, ...}: let
  inherit (config) configPath;
in {
  flake.modules.nixos.noctalia = _: {
    programs.noctalia = {
      enable = true;
      systemd.enable = true;
    };
  };

  flake.modules.home.noctalia = {
    config,
    lib,
    osConfig,
    ...
  }: let
    allowSuspend = osConfig.systemd.sleep.settings.Sleep.AllowSuspend or true;
  in {
    # Hyprlock also uses the default wallpaper.
    home.file."Pictures/Wallpapers" = {
      source = configPath + "/themes/wallpapers";
      recursive = true;
    };

    xdg.configFile."noctalia/config.toml".text =
      builtins.readFile (configPath + "/noctalia/config.toml")
      + ''
        [shell.session]
        actions = [
          { action = "command", label = "Lock", glyph = "lock", command = "loginctl lock-session" },
          { action = "logout" },
          ${lib.optionalString allowSuspend ''{ action = "command", label = "Suspend", glyph = "bedtime", command = "systemctl suspend" },''}
          { action = "reboot" },
          { action = "shutdown" },
        ]

        [wallpaper.default]
        path = "${config.home.homeDirectory}/Pictures/Wallpapers/wallpaper.png"
      '';
  };
}
