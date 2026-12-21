{config, ...}: {
  flake.modules.nixos.bluetooth-prompts = _: {
    # Keep pairing codes out of notification history and require explicit decisions.
    nixpkgs.overlays = [
      (_: prev: {
        blueman = prev.blueman.overrideAttrs (old: {
          patches = (old.patches or []) ++ [./blueman-agent-dialogs.patch];
        });
      })
    ];

    home-manager.users.${config.username} = {
      dconf.settings."org/blueman/general".notification-daemon = true;
      services.blueman-applet.enable = true;
      systemd.user.services.blueman-applet.Service = {
        Type = "dbus";
        BusName = "org.blueman.Applet";
        Restart = "on-failure";
        RestartSec = 3;
      };

      # The graphical-session service owns startup instead of XDG autostart.
      xdg.configFile."autostart/blueman.desktop".text = ''
        [Desktop Entry]
        Type=Application
        Name=Blueman Applet
        Hidden=true
      '';
    };
  };
}
