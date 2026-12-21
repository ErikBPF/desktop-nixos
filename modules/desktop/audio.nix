_: {
  flake.modules.nixos.audio = {pkgs, ...}: let
    # Virtual "NoiseTorch Microphone" exposed by the filter-chain below.
    virtSrc = "effect_output.noisetorch";
    # Capture side of the filter-chain (where the real mic feeds in).
    filtIn = "effect_input.noisetorch";

    # Hotplug daemon: keeps the RNNoise capture wired to the preferred hardware
    # mic, and re-asserts the treated source as the default. Preference order is
    # explicit (Hollyland wireless > Scarlett 2i2 > built-in > priority) so a
    # newly plugged interface cannot silently take over dictation. The capture
    # node has autoconnect=false (see filter-chain config) so it never auto-links
    # to the default source — that would feed the virtual source back into
    # itself. Only this script links it, deterministically.
    autobind = pkgs.writeShellApplication {
      name = "noisetorch-autobind";
      runtimeInputs = with pkgs; [pipewire wireplumber jq gnugrep coreutils];
      text = ''
        FILT_IN="${filtIn}"
        VIRT_SRC="${virtSrc}"

        log() { echo "noisetorch-autobind: $*" >&2; }

        mic_output_ports() { pw-link -o 2>/dev/null | grep -E "^$1:" || true; }
        filter_input_ports() { pw-link -i 2>/dev/null | grep -E "^''${FILT_IN}:" || true; }

        # Reconcile from a single pw-dump snapshot. Poll-based, NOT event-based:
        # every pw-dump/pw-link/wpctl call is itself a transient pipewire client
        # whose connect+disconnect emits bus events — a pw-mon watcher would react
        # to its own footprints and spin forever. Polling a cached snapshot
        # sidesteps that. Idempotent: relink only when the bound mic changed;
        # set-default only when the treated source isn't already the default.
        reconcile() {
          local dump fid mic linked curdef vid inports outports

          dump="$(pw-dump)" || return 0

          fid="$(jq -r --arg n "$FILT_IN" \
            'first(.[]|select(.info.props["node.name"]==$n)|.id)//empty' <<< "$dump")"
          [ -z "$fid" ] && return 0 # filter graph not up yet

          # Choice order lives in noisetorch-mic.jq so it stays readable and
          # testable outside the shell loop.
          mic="$(jq -r -f ${./noisetorch-mic.jq} <<< "$dump")"
          [ -z "$mic" ] && return 0 # no hardware mic present

          linked="$(jq -r --arg fid "$fid" '
            (map(select(.type=="PipeWire:Interface:Node"))
             | map({key:(.id|tostring), value:.info.props["node.name"]}) | from_entries) as $names
            | .[] | select(.type=="PipeWire:Interface:Link")
                  | select(((.info.props["link.input.node"])|tostring)==$fid)
                  | $names[((.info.props["link.output.node"])|tostring)]//empty' <<< "$dump" \
            | sort -u)"

          if [ "$linked" != "$mic" ]; then
            # drop stale links, then mix every mic capture port into the (mono)
            # filter input. Handles mono mics (capture_MONO) and stereo (FL/FR).
            jq -r --arg fid "$fid" '
              .[] | select(.type=="PipeWire:Interface:Link")
                  | select(((.info.props["link.input.node"])|tostring)==$fid) | .id' <<< "$dump" \
              | while read -r lid; do [ -n "$lid" ] && pw-link -d "$lid" 2>/dev/null || true; done
            inports="$(filter_input_ports)"
            outports="$(mic_output_ports "$mic")"
            if [ -n "$inports" ] && [ -n "$outports" ]; then
              while read -r op; do
                [ -z "$op" ] && continue
                while read -r ip; do
                  [ -z "$ip" ] && continue
                  pw-link "$op" "$ip" 2>/dev/null || true
                done <<< "$inports"
              done <<< "$outports"
              log "bound $mic -> noisetorch"
            fi
          fi

          curdef="$(jq -r '
            first(.[]|select(.type=="PipeWire:Interface:Metadata")
                     |.metadata[]?|select(.key=="default.audio.source")|.value.name)//empty' <<< "$dump")"
          if [ "$curdef" != "$VIRT_SRC" ]; then
            vid="$(jq -r --arg n "$VIRT_SRC" \
              'first(.[]|select(.info.props["node.name"]==$n)|.id)//empty' <<< "$dump")"
            [ -n "$vid" ] && wpctl set-default "$vid" 2>/dev/null \
              && log "default source -> $VIRT_SRC"
          fi
        }

        # Poll. 5s is well under human hotplug expectations; reconcile is a no-op
        # (no pipewire mutations, just one pw-dump) when nothing moved.
        while true; do
          reconcile
          sleep 5
        done
      '';
    };
  in {
    environment.systemPackages = [pkgs.pipewire.jack];
    services.pulseaudio.enable = false;
    services.pipewire = {
      enable = true;
      alsa = {
        enable = true;
        support32Bit = true;
      };
      pulse.enable = true;
      wireplumber.enable = true;
      # Makes librnnoise_ladspa.so resolvable on pipewire's LADSPA_PATH.
      extraLadspaPackages = [pkgs.rnnoise-plugin];

      # Declarative NoiseTorch-equivalent: the same RNNoise LADSPA plugin
      # NoiseTorch loads, but as a PipeWire filter-chain — no GUI, no setcap
      # wrapper, no Hyprland startup hack, survives reboot. High priority.session
      # so wireplumber picks it as the default mic; the daemon above re-asserts it.
      extraConfig.pipewire."99-noisetorch-source" = {
        "context.modules" = [
          {
            name = "libpipewire-module-filter-chain";
            args = {
              "node.description" = "NoiseTorch Microphone (RNNoise)";
              "media.name" = "NoiseTorch Microphone (RNNoise)";
              "filter.graph" = {
                nodes = [
                  {
                    type = "ladspa";
                    name = "rnnoise";
                    # Bare name, not an absolute path: pipewire's ladspa loader
                    # always prepends its LADSPA search dirs, so an abspath turns
                    # into "/usr/lib/ladspa//nix/store/…" → ENOENT. The dir is
                    # supplied via LADSPA_PATH from extraLadspaPackages above.
                    plugin = "librnnoise_ladspa";
                    label = "noise_suppressor_mono";
                    # VAD threshold %: higher = more aggressive gating. 95 = max
                    # (was 30 on the old NoiseTorch hack). Voice-gates hard.
                    control."VAD Threshold (%)" = 95;
                  }
                ];
              };
              "audio.rate" = 48000;
              "audio.position" = ["MONO"];
              "capture.props" = {
                "node.name" = filtIn;
                "node.passive" = true;
                # Never auto-link: only noisetorch-autobind wires this, so the
                # virtual source can be default without feeding back into itself.
                "node.autoconnect" = false;
              };
              "playback.props" = {
                "node.name" = virtSrc;
                "media.class" = "Audio/Source";
                "priority.session" = 2000;
              };
            };
          }
        ];
      };
    };
    security.rtkit.enable = true;

    # rtkit alone wasn't elevating PipeWire: data-loop.0 (the thread that feeds
    # the DAC) ran SCHED_OTHER prio 0, so under heavy CPU load it lost the race
    # to fill the buffer → DAC starved → playback audibly slowed/stretched.
    # Root cause: no PAM rtprio/memlock limits (ulimit -r was 0), so module-rt's
    # direct sched_setscheduler(SCHED_FIFO) hit EPERM. Granting @audio the RT
    # budget lets module-rt put the audio loop on a realtime policy that
    # preempts ordinary compute. memlock unlimited stops RT pages being swapped.
    security.pam.loginLimits = [
      {
        domain = "@audio";
        item = "rtprio";
        type = "-";
        value = "95";
      }
      {
        domain = "@audio";
        item = "memlock";
        type = "-";
        value = "unlimited";
      }
      {
        domain = "@audio";
        item = "nice";
        type = "-";
        value = "-19";
      }
    ];

    systemd.user.services.noisetorch-autobind = {
      description = "Wire NoiseTorch (RNNoise) source to the active mic and keep it default";
      after = ["pipewire.service" "wireplumber.service"];
      wantedBy = ["default.target"];
      serviceConfig = {
        ExecStart = "${autobind}/bin/noisetorch-autobind";
        Restart = "on-failure";
        RestartSec = 2;
      };
    };
  };
}
