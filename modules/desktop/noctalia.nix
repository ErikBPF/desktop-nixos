{config, ...}: let
  inherit (config) configPath;
in {
  flake.modules.nixos.noctalia = _: {
    programs.noctalia = {
      enable = true;
      systemd.enable = true;
    };
  };

  flake.modules.home.noctalia = {config, ...}: {
    # Hyprlock also uses the default wallpaper.
    home.file."Pictures/Wallpapers" = {
      source = configPath + "/themes/wallpapers";
      recursive = true;
    };

    xdg.configFile."noctalia/config.toml".text =
      builtins.readFile (configPath + "/noctalia/config.toml")
      + ''
        [wallpaper.default]
        path = "${config.home.homeDirectory}/Pictures/Wallpapers/wallpaper.png"
      '';
  };
}
