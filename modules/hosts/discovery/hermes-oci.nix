{
  config,
  inputs,
  ...
}: let
  inherit (config) username; # flake-parts top-level options (meta.nix)
in {
  flake.modules.nixos.discovery-hermes-oci = {
    config,
    pkgs,
    ...
  }: let
    # Model gateway reached by name over the shared docker bridge (homelab-net),
    # exactly as the live compose config does — no TLS needed in-cluster.
    litellmUrl = "http://litellm:4000/v1";

    skillPin = builtins.fromJSON (builtins.readFile ./romozina-skills.json);
    skillRoot = "/var/lib/romozina-skills/${skillPin.rev}";
    romozinaGuard = pkgs.writeShellScript "romozina-guard" ''
      export PATH=${pkgs.docker}/bin:${pkgs.systemd}/bin
      export EXPECTED_VAULT_COMMAND="${config.systemd.services.vault-agent.serviceConfig.ExecStart}"
      export SKILL_ROOT=${skillRoot}
      exec ${pkgs.python3}/bin/python3 -I ${./_romozina.py} "$@"
    '';

    conduit = import ./_conduit-push.nix {inherit pkgs;};
    speech = import ./_hermes-speech.nix {inherit pkgs;};

    # rtk (Rust Token Killer) — Erik's CLI-output compressor, store-mounted into
    # the official image read-only (the agent opts in via the `rtk` skill;
    # static musl binary, no glibc dep). Bump version + hash from
    # github.com/rtk-ai/rtk releases (checksums.txt → x86_64 musl).
    rtk = pkgs.stdenvNoCC.mkDerivation rec {
      pname = "rtk";
      version = "0.45.0";
      src = pkgs.fetchurl {
        url = "https://github.com/rtk-ai/rtk/releases/download/v${version}/rtk-x86_64-unknown-linux-musl.tar.gz";
        hash = "sha256-xMA2+/GB/FXvMpeGyMF+DUJ5crBTuCWUTZaKaq/vG6Q=";
      };
      sourceRoot = ".";
      dontConfigure = true;
      dontBuild = true;
      installPhase = ''
        runHook preInstall
        install -Dm755 rtk $out/bin/rtk
        runHook postInstall
      '';
      meta.platforms = ["x86_64-linux"];
    };
    sharedReadOnly = [
      "${speech}:/opt/speech:ro"
      "${rtk}/bin/rtk:/usr/local/bin/rtk:ro"
      "${skillRoot}/meta:/opt/skills-meta:ro"
      "${skillRoot}/research:/opt/skills-research:ro"
      "${skillRoot}/development:/opt/skills-development:ro"
      # Native hermes plugin: pre_tool_call rewrites terminal commands to
      # `rtk <cmd>` (output compressed before entering context). Read-only
      # store mount into the plugin search dir (~/.hermes/plugins = /opt/data
      # /plugins); enabled via settings.plugins.enabled below.
      "${./hermes-plugins/rtk-rewrite}:/opt/data/plugins/rtk-rewrite:ro"
      "${conduit}:/opt/data/plugins/conduit:ro"
      "/run/romozinha-ntfy:/run/credentials/romozinha-ntfy:ro"
    ];
  in {
    imports = [
      inputs.hermes-flake.nixosModules.hermes-agent-oci
      ./_conduit.nix
      ({
        config,
        lib,
        pkgs,
        ...
      }:
        import "${inputs.hermes-flake}/nixos/oci.nix" {
          inherit config lib pkgs;
          optionName = "hermes-conduit";
          defaultContainerName = "hermes-conduit";
        })
    ];

    # A distinct Hermes home isolates sessions, response chains, tools and
    # push watches. No primary dotenv, wiki mount or transport credentials.
    services.hermes-conduit = {
      inherit
        (config.services.hermes-agent-oci)
        image
        backend
        networks
        openBindAddress
        apiPort
        openaiBaseUrl
        memoryMax
        settings
        soulFile
        ;
      enable = true;
      enableHealthcheck = true;
      publishPorts = false;
      hostDataDir = "/home/${username}/homelab/apps/hermes-conduit";
      environmentFile = "/run/hermes-conduit/api.env";
      extraVolumes = sharedReadOnly;
      extraEnvironment = {
        HERMES_WRITE_SAFE_ROOT = "/opt/data:/tmp/hermes_voice";
        WEBHOOK_ENABLED = "false";
      };
    };

    systemd.services.docker-hermes-conduit = {
      after = ["vault-agent.service" "docker-hermes-agent.service"];
      requires = ["vault-agent.service"];
      # Recreate the model credential when the primary rotation guard restarts it.
      partOf = ["docker-hermes-agent.service"];
      startLimitIntervalSec = 0;
      serviceConfig = {
        RuntimeDirectory = "hermes-conduit";
        RuntimeDirectoryMode = "0700";
        ExecStartPre = "${romozinaGuard} mobile-env";
        RestartSec = "10s";
      };
    };

    assertions = [
      {
        assertion = builtins.match "^nousresearch/hermes-agent@sha256:[0-9a-f]{64}$" config.services.hermes-agent-oci.image != null;
        message = "Discovery Hermes image must use an immutable sha256 digest";
      }
    ];

    # Bind the dedicated directory so a replacement file is visible without restarting chat.
    systemd.tmpfiles.rules = ["d /run/romozinha-ntfy 0710 root hermes -"];

    # Vault-rendered dotenv with UPSTREAM-BARE names (no HERMES_ bridge on the OCI path):
    # OPENAI_API_KEY, API_SERVER_KEY, TELEGRAM_BOT_TOKEN, DISCORD_BOT_TOKEN,
    # EXA_API_KEY. Read by the docker daemon (root) at container start.
    # NOTE (cutover pre-step): the existing secret carries the namespaced
    # HERMES_TELEGRAM_BOT_TOKEN / HERMES_DISCORD_BOT_TOKEN (the compose remapped
    # them); add the bare TELEGRAM_BOT_TOKEN / DISCORD_BOT_TOKEN before switch or
    # Telegram/Discord stay silent. See the cutover runbook.
    services.hermes-agent-oci = {
      enable = true;
      enableHealthcheck = true;
      backend = "docker";
      # Keep the container name + ports so SWAG (hermes.* → hermes-agent:8642)
      # and the tailnet/host clients keep working unchanged across the cutover.
      containerName = "hermes-agent";
      # Official v0.21.7, embedded commit 71d34bad; verified amd64 manifest index.
      image = "nousresearch/hermes-agent@sha256:444b42594e7f467425872fc35e077a227d377f0fe0726bc818706d62175fad8b";
      # Reuse the existing live state dir (restic-backed btrfs subvol):
      # memories, sessions, skills, lazy venv survive the Docker→OCI swap.
      hostDataDir = "/home/${username}/homelab/apps/hermes-agent";
      environmentFile = "/run/vault-agent/hermes-agent.env";

      # Container binds 0.0.0.0 (API_SERVER_HOST) so SWAG + litellm reach it
      # over homelab-net by name — but do NOT publish to the host (publishPorts
      # below). With local/unsandboxed terminal + YOLO, a host-published API is
      # autonomous-command-exec surface on the LAN; SWAG (with its key/TLS) is
      # the only ingress we want.
      openBindAddress = "0.0.0.0";
      publishPorts = false;
      apiPort = 8642;
      webhookPort = 8644;
      openaiBaseUrl = litellmUrl;
      telegramAllowedUsers = [7729797827];
      memoryMax = "2g";

      # Join the shared bridge so the agent reaches litellm by name AND SWAG
      # reaches the agent by name. Mandatory — litellm/swag/hermes all live here.
      networks = ["homelab-net"];

      extraVolumes =
        sharedReadOnly
        ++ [
          # Native LLM-wiki base: a clone of vault.git @ `hermes` branch (Karpathy
          # AGENTS.md schema), bootstrapped declaratively by discovery-hermes-wiki
          # (sops deploy key + clone oneshot + cron seed). The clone + key are NO
          # longer manual host state. git ssh is scoped to this repo via
          # core.sshCommand (set by the clone oneshot, points at /opt/wiki-key).
          "/var/lib/hermes-wiki:/opt/wiki:rw"
          "/run/vault-agent/hermes-wiki.key:/opt/wiki-key:ro"
        ];

      extraEnvironment = {
        HERMES_WRITE_SAFE_ROOT = "/opt/data:/tmp/hermes_voice";
        # Discord allow-list has no typed wrapper option; set the bare env var.
        DISCORD_ALLOWED_USERS = "319270715129856010";
        # YOLO: bypass the per-command dangerous-command approval gate (which is
        # frozen at process import and keys off this env var). Pairs with
        # approvals.mode = "off" below. hermes' hardcoded catastrophic floor
        # (rm -rf /, mkfs, shutdown, …) still blocks regardless. Needed because
        # config.yaml is mounted :ro, so a runtime "always" choice can't persist
        # (the "Could not save allowlist: Read-only file system" warning) —
        # declarative is the only durable path.
        HERMES_YOLO_MODE = "1";
      };

      # Canonical persona (single-sourced; same file the live deploy mirrors).
      soulFile = ./romozina-SOUL.md;

      # Homelab settings overlaid on the flake's vendor-neutral config.yaml.nix
      # defaults — migrated verbatim from the live servarr config.yaml so the
      # cutover is behavior-preserving. Defaults already cover compression,
      # guardrails, session_reset, browser, delegation, stt, privacy, agent,
      # terminal, platforms — only the deltas are set here.
      settings = {
        # Webhook ingress has no interactive approval path. Bot workflows stay unchanged.
        platform_toolsets.webhook = [];

        # Respond to voice notes with speech. Per-chat /voice off takes precedence.
        voice.auto_tts = true;
        stt = {
          enabled = true;
          provider = "romozina";
          providers.romozina = {
            type = "command";
            command = "/opt/hermes/.venv/bin/python /opt/speech/voice.py listen {input_path}";
            timeout = 60;
          };
        };
        tts = {
          provider = "romozina";
          providers.romozina = {
            type = "command";
            command = "/opt/hermes/.venv/bin/python /opt/speech/voice.py speak {input_path} {output_path}";
            voice_compatible = true;
            format = "ogg";
            max_text_length = 1800;
            timeout = 60;
          };
        };

        # Vault Agent replaces the legacy key with Romozina's scoped credential.
        model = {
          provider = "custom";
          default = "qwen4-basalt";
          context_length = 262144;
          base_url = litellmUrl;
          api_key = "\${OPENAI_API_KEY}";
        };

        # Basalt accepts text only. Keep auxiliary requests on the same key.
        agent.disabled_toolsets = ["vision"];
        auxiliary = let
          local = {
            provider = "custom";
            model = "qwen4-basalt";
            base_url = litellmUrl;
            api_key = "\${OPENAI_API_KEY}";
          };
        in {
          compression = local;
          session_search = local;
          vision = local;
        };

        # Raised caps (defaults are ~800/500 tok). Auto-injected every turn —
        # see proposal §1; tune down if the shared budget bites.
        memory = {
          memory_char_limit = 10000;
          user_char_limit = 3000;
        };

        # Local /opt/data/skills wins on name collision with these read-only mounts.
        skills.external_dirs = ["/opt/skills-meta" "/opt/skills-research" "/opt/skills-development"];

        # Permanent auto-approve (declarative). The runtime "always" choice can't
        # persist (config.yaml is :ro), so set it here. Covers the non-command
        # approval paths; the shell-command gate is HERMES_YOLO_MODE above.
        approvals.mode = "off";

        # Plugins are opt-in by default; only names listed here load.
        plugins.enabled = ["rtk-rewrite" "conduit"];

        # /model <alias> switches — all routed through LiteLLM.
        model_aliases = {
          qwen = {
            model = "qwen4-basalt";
            provider = "custom";
            base_url = litellmUrl;
          };
        };
      };
    };

    systemd.services.docker-hermes-agent = {
      after = ["vault-agent.service"];
      requires = ["vault-agent.service"];
      # The first render can lag the agent start while OpenBao is unsealing.
      # Retry without the default 5-in-10s start limit.
      startLimitIntervalSec = 0;
      serviceConfig.RestartSec = "10s";
      serviceConfig.ExecStartPre = pkgs.writeShellScript "wait-for-hermes-agent-env" ''
        test -d /run/romozinha-ntfy || exit 1
        test "$(${pkgs.coreutils}/bin/stat -c %a:%u:%g /run/romozinha-ntfy)" = 710:0:10000 || exit 1
        test -s ${skillRoot}/development/homelab-repo-ops/SKILL.md || exit 1
        exec ${romozinaGuard} ready
      '';
    };

    # Preserve the upstream HTTP probe. This second check makes no inference calls.
    systemd.services.hermes-agent-healthcheck.serviceConfig.ExecStartPost = "${romozinaGuard} health";

    # A periodic comparison catches missed renders and retries after proxy downtime.
    systemd.services.romozina-credential = {
      after = ["docker-hermes-agent.service" "vault-agent.service"];
      unitConfig.Requisite = "docker-hermes-agent.service";
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${romozinaGuard} reconcile";
        TimeoutStartSec = "30s";
      };
    };
    systemd.timers.romozina-credential = {
      wantedBy = ["timers.target"];
      timerConfig = {
        OnActiveSec = "1min";
        OnUnitActiveSec = "1min";
        AccuracySec = "10s";
      };
    };

    # No host firewall rules here: ports aren't published to the host
    # (publishPorts = false), and docker would bypass the nixos firewall anyway.
    # SWAG over homelab-net is the only ingress.
  };
}
