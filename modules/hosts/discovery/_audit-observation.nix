observer: {pkgs, ...}: {
  systemd.services.openbao-audit-observation = {
    description = "Summarize OpenBao audit responses locally for the preceding hour";
    path = [pkgs.jq pkgs.gawk pkgs.coreutils];
    serviceConfig = {
      Type = "oneshot";
      StateDirectory = "openbao-audit-observation";
      StateDirectoryMode = "0700";
      UMask = "0077";
      TimeoutStartSec = "2min";
      NoNewPrivileges = true;
      PrivateNetwork = true;
      ProtectHome = true;
      ProtectSystem = "strict";
      CapabilityBoundingSet = ["CAP_DAC_READ_SEARCH"];
    };
    script = ''
      ${pkgs.bash}/bin/bash ${observer} > "$STATE_DIRECTORY/latest.tmp"
      mv -f "$STATE_DIRECTORY/latest.tmp" "$STATE_DIRECTORY/latest.json"
    '';
  };

  systemd.timers.openbao-audit-observation = {
    wantedBy = ["timers.target"];
    timerConfig = {
      OnCalendar = "hourly";
      AccuracySec = "1s";
      Persistent = true;
    };
  };
}
