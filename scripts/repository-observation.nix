# Standalone user units. Building this package does not install or start them.
{pkgs}: let
  inherit (pkgs) lib;
  path = lib.makeBinPath [pkgs.git pkgs.bubblewrap pkgs.clamav pkgs.gitleaks];
  timer = cadence: calendar:
    pkgs.writeTextDir "lib/systemd/user/repository-observation-${cadence}.timer" ''
      [Unit]
      Description=Schedule ${cadence} offline repository observation

      [Timer]
      OnCalendar=${calendar}
      Persistent=true
      Unit=repository-observation@${cadence}.service

      [Install]
      WantedBy=timers.target
    '';
  runner = pkgs.runCommand "repository-observation-runner" {} ''
    mkdir -p "$out/scripts" "$out/modules/services"
    cp ${./repository-observation.py} "$out/scripts/repository-observation.py"
    cp ${./repository-scan.py} "$out/scripts/repository-scan.py"
    cp ${./gitleaks-metadata.tmpl} "$out/scripts/gitleaks-metadata.tmpl"
    cp ${../modules/services/_host-integrity-run.py} "$out/modules/services/_host-integrity-run.py"
    cp ${../modules/services/_host-integrity-report.py} "$out/modules/services/_host-integrity-report.py"
  '';
  service = pkgs.writeTextDir "lib/systemd/user/repository-observation@.service" ''
    [Unit]
    Description=Observe local and public repository snapshots (%i)
    ConditionHost=kepler

    [Service]
    Type=oneshot
    UMask=0077
    Environment=PATH=${path} GIT_ALLOW_PROTOCOL= GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
    ExecStart=${pkgs.python3}/bin/python3 -IB ${runner}/scripts/repository-observation.py %h/Documents/erik /fast/apps/clamav %h/.local/state/repository-observation %i --refresh-public
    ExecStopPost=${pkgs.python3}/bin/python3 -IB ${runner}/scripts/repository-observation.py --metrics %h/.local/state/repository-observation %i /var/lib/node-exporter-textfile
    Nice=15
    IOSchedulingClass=idle
    NoNewPrivileges=yes
    TimeoutStartSec=110min
  '';
in
  pkgs.symlinkJoin {
    name = "kepler-repository-observation";
    paths = [
      service
      (timer "daily" "*-*-* 06:30:00 UTC")
      (timer "history" "Sun *-*-* 08:30:00 UTC")
    ];
  }
