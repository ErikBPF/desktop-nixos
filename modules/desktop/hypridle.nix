_: {
  flake.modules.home.hypridle = {
    config,
    pkgs,
    ...
  }: {
    services.hypridle = {
      enable = true;
      settings = {
        general = {
          # Keep an active locker alive when Home Manager restarts Hypridle.
          lock_cmd = "pidof hyprlock || ${pkgs.systemd}/bin/systemd-run --user --unit=hyprlock --collect --service-type=exec ${config.programs.hyprlock.package}/bin/hyprlock";
          before_sleep_cmd = "loginctl lock-session";
          after_sleep_cmd = "hyprctl dispatch 'hl.dsp.dpms({ action = \"enable\" })'";
        };
        listener = [
          {
            timeout = 300;
            on-timeout = "loginctl lock-session";
          }
          {
            timeout = 330;
            on-timeout = "hyprctl dispatch 'hl.dsp.dpms({ action = \"disable\" })'";
            on-resume = "hyprctl dispatch 'hl.dsp.dpms({ action = \"enable\" })'";
          }
        ];
      };
    };
  };
}
