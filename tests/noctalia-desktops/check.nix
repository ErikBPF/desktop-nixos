configs:
builtins.map (
  name: let
    c = configs.${name}.config;
    h = c.home-manager.users.erik;
    shell = builtins.fromTOML h.xdg.configFile."noctalia/config.toml".text;
    units = h.systemd.user.services;
  in
    assert c.stylix.release == c.system.nixos.release;
    assert h.stylix.release == h.home.version.release;
    assert h.programs.rofi.settings.terminal == "ghostty";
    assert builtins.any (p: (p.outputName or "") == "jack" && p.outPath == c.services.pipewire.package.jack.outPath) c.environment.systemPackages;
    assert c.programs.noctalia.enable && c.programs.noctalia.systemd.enable;
    assert !c.programs.noctalia.recommendedServices.enable;
    assert !h.services.mako.enable && !h.programs.wlogout.enable;
    assert !(units ? quickshell || units ? awww-daemon || units ? awww-wallpaper);
    assert h.home.file ? "Pictures/Wallpapers";
    assert shell.wallpaper.default.path == "${h.home.homeDirectory}/Pictures/Wallpapers/wallpaper.png";
    assert h.services.hypridle.enable && h.programs.hyprlock.enable && h.services.cliphist.enable;
    assert !shell.lockscreen.enabled && !shell.shell.clipboard_enabled;
    assert !shell.audio.enable_sounds;
    assert (map (entry: entry.command or entry.action) shell.shell.session.actions)
    == ["loginctl lock-session" "logout"]
    ++ configs.${name}.lib.optional (name == "pathfinder") "systemctl suspend"
    ++ ["reboot" "shutdown"];
    assert shell.widget.workspaces.hide_when_empty;
    assert (map (group: group.members) shell.bar.default.capsule_group)
    == [
      ["workspaces" "media"]
      ["clock"]
      ["cpu" "ram" "disk" "battery" "mic" "volume" "tray" "session"]
    ]; name
) ["challenger" "endeavour" "pathfinder"]
