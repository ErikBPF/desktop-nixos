{config, ...}: let
  flakeConfig = config;
in {
  flake.modules.nixos.kepler-tmux-persistence = {
    config,
    lib,
    pkgs,
    ...
  }: let
    home = "/home/${flakeConfig.username}";
    runtime = "/run/user/${toString config.users.users.${flakeConfig.username}.uid}";
    userManager = "user@${toString config.users.users.${flakeConfig.username}.uid}.service";
    homelab = "/fast/compute/${flakeConfig.username}/Documents/erik/homelab";
    dataplatform = "/fast/compute/${flakeConfig.username}/Documents/nstech/dataplatform";
    servicePath = "/run/wrappers/bin:${home}/.nix-profile/bin:/run/current-system/sw/bin";
    resurrect = "${pkgs.tmuxPlugins.resurrect}/share/tmux-plugins/resurrect";
    resurrectDir = "${home}/.local/share/tmux/resurrect-kepler";
    restore = pkgs.writeShellScript "kepler-tmux-restore" ''
      for _ in $(${pkgs.coreutils}/bin/seq 1 40); do
        ${pkgs.tmux}/bin/tmux -N show-options -s exit-empty >/dev/null 2>&1 && break
        ${pkgs.coreutils}/bin/sleep 0.1
      done
      ${pkgs.tmux}/bin/tmux -N run-shell ${resurrect}/scripts/restore.sh
      # Resurrect restores pane titles, not the OpenCode process. Rewrap the
      # surviving shells around their backend session; best effort by design.
      KEPLER_TMUX=${pkgs.tmux}/bin/tmux KEPLER_SHELL=${pkgs.zsh}/bin/zsh ${pkgs.python3}/bin/python3 ${./_kepler-opencode-resume.py} || true
    '';
  in {
    # Kepler's default tmux server is the one sk/tmux-resume uses. The NixOS
    # tmux module's secureSocket default exports TMUX_TMPDIR through
    # /etc/set-environment, so `%t` in this unit is the same runtime directory
    # the SSH clients resolve. Keep the server alive without clients and
    # restore the last snapshot before a client lists sessions.
    programs.tmux = {
      plugins = [pkgs.tmuxPlugins.resurrect];

      # Kepler does not import m.home.tmux, so these NixOS defaults otherwise
      # stay at tmux's 500 ms escape delay and 2k-line scrollback.
      escapeTime = 10;
      historyLimit = 50000;

      # Only resize the active window when clients of different sizes share a
      # session; background windows keep their layout.
      aggressiveResize = true;

      extraConfig = ''
        set -g exit-empty off
        set -g destroy-unattached off
        set -g @resurrect-dir "${resurrectDir}"
        set -g @resurrect-processes '"nvim->nvim" ssh'
        # OSC 8 hyperlinks survive for the xterm-256color clients Ghostty
        # presents over SSH. Truecolor is left to tmux detection.
        set -ga terminal-features "xterm*:hyperlinks"
        # Temporarily yield the mouse to the outer terminal: native drag
        # selection and Ctrl+click links work while this is off.
        bind F12 if-shell -F '#{?mouse,1,0}' 'set -g mouse off; display-message "tmux mouse off: native selection/links"' 'set -g mouse on; display-message "tmux mouse on"'
      '';
    };

    systemd.user.services.kepler-tmux = {
      description = "Persistent Kepler tmux server";
      # A switch must not restart the server: it would kill live panes. The
      # restore hook activates on the next explicit restart or reboot.
      unitConfig.X-RestartIfChanged = false;
      serviceConfig = {
        # A live tmux server means a client or an earlier boot already owns
        # the socket; skip the unit instead of fighting it. Probe the server,
        # not sessions: this module keeps a sessionless server alive.
        ExecCondition = "${pkgs.bash}/bin/bash -c '! ${pkgs.tmux}/bin/tmux -N list-sessions >/dev/null 2>&1'";
        ExecStart = "${pkgs.tmux}/bin/tmux -D";
        ExecStartPost = "-${restore}";
        ExecStop = "-${pkgs.tmux}/bin/tmux -N run-shell '${resurrect}/scripts/save.sh quiet'";
        Environment = [
          "TMUX_TMPDIR=%t"
          "PATH=${servicePath}"
        ];
        Restart = "on-failure";
        RestartSec = 2;
      };
    };

    systemd.services.kepler-tmux-defaults = {
      description = "Restore Kepler tmux and fill default project sessions";
      wantedBy = ["multi-user.target"];
      requires = [userManager];
      after = ["local-fs.target" "zfs-mount.service" userManager];
      unitConfig = {
        RequiresMountsFor = [homelab dataplatform];
        AssertPathIsMountPoint = "/fast";
      };
      path = [pkgs.tmux pkgs.systemd];
      environment = {
        HOME = home;
        XDG_RUNTIME_DIR = runtime;
        TMUX_TMPDIR = runtime;
      };
      serviceConfig = {
        Type = "oneshot";
        User = flakeConfig.username;
        RemainAfterExit = true;
      };
      script = ''
        homelab=${lib.escapeShellArg homelab}
        dataplatform=${lib.escapeShellArg dataplatform}
        for directory in "$homelab" "$dataplatform"; do
          if [[ ! -d "$directory" ]]; then
            echo "Project directory is unavailable: $directory" >&2
            exit 1
          fi
        done
        # This is the sole boot trigger: restoration must wait for /fast too.
        systemctl --user start kepler-tmux.service
        for prefix in l w; do
          if [[ "$prefix" == l ]]; then
            directory=$homelab
          else
            directory=$dataplatform
          fi
          for index in {1..10}; do
            session="$prefix$index"
            if ! tmux -N has-session -t "=$session" 2>/dev/null; then
              tmux -N new-session -d -s "$session" -c "$directory"
            fi
          done
        done
      '';
    };

    systemd.user.services.kepler-tmux-save = {
      description = "Save Kepler tmux session state";
      serviceConfig = {
        Type = "oneshot";
        ExecCondition = "${pkgs.tmux}/bin/tmux -N has-session";
        ExecStart = "${pkgs.tmux}/bin/tmux -N run-shell '${resurrect}/scripts/save.sh quiet'";
        Environment = [
          "TMUX_TMPDIR=%t"
          "PATH=${servicePath}"
        ];
      };
    };

    systemd.user.timers.kepler-tmux-save = {
      description = "Periodically save Kepler tmux session state";
      wantedBy = ["timers.target"];
      timerConfig = {
        OnStartupSec = "5min";
        OnUnitActiveSec = "15min";
        Unit = "kepler-tmux-save.service";
      };
    };
  };
}
