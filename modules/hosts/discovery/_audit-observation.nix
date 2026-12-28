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
      cd "$STATE_DIRECTORY"
      publish() {
        local window receipt
        window=$(jq -er '
          if .approle_issuance.successful_responses > 0 then .window_end_seconds else 0 end
        ' pending.json 2>/dev/null)
        [[ "$window" =~ ^[0-9]+$ ]]
        if [[ "$window" != 0 ]]; then
          receipt="issuance-$window.json"
          if [[ -f "$receipt" ]]; then
            # A previous run may have linked the receipt before being interrupted.
            [[ "$(<pending.json)" == "$(<"$receipt")" ]]
          else
            ln -T pending.json "$receipt"
          fi
        fi
        mv -T pending.json latest.json
      }
      if [[ -e pending.json ]]; then publish; fi
      # Keep the same completed hour across log rotation and the retry.
      export AUDIT_WINDOW_END=$(( $(date +%s) / 3600 * 3600 ))
      if ! report=$(${pkgs.bash}/bin/bash ${observer}); then
        sleep 5
        report=$(${pkgs.bash}/bin/bash ${observer})
      fi
      staged=$(mktemp .staging.XXXXXXXX)
      trap 'rm -f -- "$staged"' EXIT
      printf '%s\n' "$report" > "$staged"
      ln -T "$staged" pending.json
      publish
    '';
  };

  systemd.timers.openbao-audit-observation = {
    wantedBy = ["timers.target"];
    timerConfig = {
      OnCalendar = "*-*-* *:05:00";
      AccuracySec = "1s";
      Persistent = true;
    };
  };
}
