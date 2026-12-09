{
  config,
  inputs,
  ...
}: let
  flakeConfig = config;
  m = flakeConfig.flake.modules;
in {
  configurations.nixos.challenger.module = {
    config,
    pkgs,
    modulesPath,
    ...
  }: let
    # OCR resolves its LiteLLM key at run time from the login environment
    # (already sourced from OpenBao), so the key never lands in
    # ~/.opencodereview/config.json.
    ocrLitellmKey = pkgs.writeShellScriptBin "ocr-litellm-key" ''
      set -eu
      if [ -z "''${LITELLM_OCR_API_KEY:-}" ]; then
        echo "ocr-litellm-key: LITELLM_OCR_API_KEY is unset; run ocr from a login shell" >&2
        exit 1
      fi
      printf '%s' "$LITELLM_OCR_API_KEY"
    '';

    # Resolves the OpenBao-backed dev secrets into a 0600 env file at login.
    # The shell sources that file, so every agent session inherits GH_TOKEN
    # without depending on $XDG_CONFIG_HOME (opencode rewrites it for its
    # children, which is what hid the gh keyring login).
    resolveDevSecrets = pkgs.writeShellApplication {
      name = "resolve-dev-secrets";
      runtimeInputs = [pkgs.coreutils pkgs.secretspec];
      text = ''
        set -eu
        state="''${XDG_STATE_HOME:-$HOME/.local/state}/secretspec"
        out="$state/dev.env"
        install -d -m 0700 "$state"
        tmp="$(mktemp "$state/.dev.env.XXXXXX")"
        trap 'rm -f "$tmp"' EXIT
        BAO_ROLE_ID="$(</run/secrets/openbao/github-token-reader-endeavour-role-id)" \
        BAO_SECRET_ID="$(</run/secrets/openbao/github-token-reader-endeavour-secret-id)" \
          secretspec export \
            --file "$HOME/.config/secretspec/desktop.toml" \
            --profile desktop \
            --format shell \
            --reason "challenger login" > "$tmp"
        chmod 0600 "$tmp"
        mv -f "$tmp" "$out"
      '';
    };
  in {
    imports = [
      (modulesPath + "/installer/scan/not-detected.nix")
      inputs.disko.nixosModules.disko
      inputs.sops-nix.nixosModules.sops
      m.nixos.profile-base
      m.nixos.profile-desktop
      m.nixos.desktop-workspaces
      # Tiger Lake / Iris Xe with the same single-NVMe layout as endeavour.
      m.nixos.endeavour-hardware
      m.nixos.challenger-networking
      m.nixos.endeavour-always-on
      m.nixos.netbird-client
      m.nixos.first-boot
      m.nixos.pangolin-newt
      m.nixos.alloy
      m.nixos.kepler-nfs
      m.nixos.btrfs-snapshots
      m.nixos.sccache-client
      m.nixos.harbor-reader
    ];

    home-manager.users.${flakeConfig.username} = {
      config,
      lib,
      pkgs,
      ...
    }: let
      sk = pkgs.writeShellScriptBin "sk" ''
        if (( $# > 0 )); then
          exec ${pkgs.openssh}/bin/ssh kepler "$@"
        fi
        exec ${config.home.profileDirectory}/bin/desktop-workspaces remote
      '';
      terminal = "${config.programs.ghostty.package}/bin/ghostty +new-window";
    in {
      imports = [
        inputs.nix-colors.homeManagerModules.default
        m.home.profile-desktop
        m.home.bluetooth-prompts
        m.home.captive-portal
        m.home.desktop-workspaces
        m.home.deepseek-harness
        m.home.monitor-layout-docked
      ];
      inherit (flakeConfig) colorScheme;

      # Dev credentials come from OpenBao through SecretSpec, over the
      # tailnet listener (plain HTTP inside WireGuard). The read-only AppRole
      # credentials are shared with endeavour; the token itself is written out
      # of band and never enters this repo.
      xdg.configFile."secretspec/desktop.toml".text = ''
        [project]
        name = "challenger-desktop"
        revision = "1.0"

        [providers.bao_home]
        uri = "openbao://100.103.52.100:8200/secret?auth=approle&tls=false"

        [profiles.desktop]
        GH_TOKEN = { description = "GitHub CLI token maintained in OpenBao", ref = { item = "iac/github", field = "token" }, providers = ["bao_home"] }
        LITELLM_OCR_API_KEY = { description = "Open Code Review LiteLLM key maintained in OpenBao", ref = { item = "home/ocr-review-litellm", field = "LITELLM_OCR_API_KEY" }, providers = ["bao_home"], required = false }
      '';

      home.packages = [pkgs.secretspec sk ocrLitellmKey];

      # Open Code Review provider routing for the /cr pre-pass. Only the
      # endpoint and model are declared here; the key comes from the helper.
      home.file.".opencodereview/config.json".text = builtins.toJSON {
        provider = "litellm";
        providers.litellm = {
          url = "https://litellm.homelab.pastelariadev.com/v1";
          model = "glm-5.3";
          api_key_cmd = "${ocrLitellmKey}/bin/ocr-litellm-key";
          # The gateway routes per session; the placeholder keeps one value
          # per OCR run, the same contract as opencode's gateway plugin.
          extra_headers = {"x-opencode-session" = "{ocr_session_key}";};
        };
      };

      wayland.windowManager.hyprland.settings = {
        # Override desktop-workspaces' forced local terminal on this client.
        terminal = lib.mkOverride 40 {_var = "${terminal} -e ${sk}/bin/sk";};
        bind = [
          {
            _args = [
              "SUPER + SHIFT + T"
              (lib.generators.mkLuaInline ''hl.dsp.exec_cmd("${terminal}")'')
            ];
          }
        ];
      };

      systemd.user.services.secretspec-export = {
        Unit.Description = "Resolve dev secrets from OpenBao into a 0600 env file";
        Service = {
          Type = "oneshot";
          ExecStart = "${resolveDevSecrets}/bin/resolve-dev-secrets";
          Restart = "on-failure";
          RestartSec = "30s";
        };
        Install.WantedBy = ["default.target"];
      };

      programs.zsh.initContent = ''
        # A stale cache keeps working when OpenBao is unreachable; the login
        # service replaces it. Break-glass: `gh auth login` (device flow).
        if [[ -r /run/secrets/openbao/github-token-reader-endeavour-role-id ]]; then
          export BAO_ROLE_ID="$(</run/secrets/openbao/github-token-reader-endeavour-role-id)"
        fi
        if [[ -r /run/secrets/openbao/github-token-reader-endeavour-secret-id ]]; then
          export BAO_SECRET_ID="$(</run/secrets/openbao/github-token-reader-endeavour-secret-id)"
        fi
        export SECRETSPEC_FILE="$HOME/.config/secretspec/desktop.toml"
        if [[ -r "''${XDG_STATE_HOME:-$HOME/.local/state}/secretspec/dev.env" ]]; then
          source "''${XDG_STATE_HOME:-$HOME/.local/state}/secretspec/dev.env"
        fi
      '';
    };

    # Shared read-only AppRole credentials with endeavour (approved clone scope).
    sops.secrets."openbao-github-token-reader-endeavour-role-id" = {
      sopsFile = ../../../secrets/sops/secrets.yaml;
      key = "openbao_github_token_reader_endeavour_role_id";
      owner = flakeConfig.username;
      mode = "0400";
      path = "/run/secrets/openbao/github-token-reader-endeavour-role-id";
    };
    sops.secrets."openbao-github-token-reader-endeavour-secret-id" = {
      sopsFile = ../../../secrets/sops/secrets.yaml;
      key = "openbao_github_token_reader_endeavour_secret_id";
      owner = flakeConfig.username;
      mode = "0400";
      path = "/run/secrets/openbao/github-token-reader-endeavour-secret-id";
    };

    sops.secrets."openbao-harbor-reader-endeavour-role-id" = {
      sopsFile = ../../../secrets/sops/secrets.yaml;
      key = "openbao_harbor_reader_endeavour_role_id";
      owner = flakeConfig.username;
      mode = "0400";
      restartUnits = ["harbor-reader.service"];
    };
    sops.secrets."openbao-harbor-reader-endeavour-secret-id" = {
      sopsFile = ../../../secrets/sops/secrets.yaml;
      key = "openbao_harbor_reader_endeavour_secret_id";
      owner = flakeConfig.username;
      mode = "0400";
      restartUnits = ["harbor-reader.service"];
    };
    services.harborReader = {
      enable = true;
      # Shares endeavour's reader until homelab-iac adds challenger to
      # harbor_reader_consumers; the shared AppRole policy only grants
      # fleet/harbor/readers/endeavour.
      secretName = "endeavour";
      address = "https://openbao.homelab.pastelariadev.com";
      roleIdFile = config.sops.secrets.openbao-harbor-reader-endeavour-role-id.path;
      secretIdFile = config.sops.secrets.openbao-harbor-reader-endeavour-secret-id.path;
      format = "docker";
      user = flakeConfig.username;
      authPath = "/run/user/1000/containers/auth.json";
    };

    system.stateVersion = "25.11";
    nixpkgs.hostPlatform = "x86_64-linux";
    hardware.cpu.intel.updateMicrocode = true;
    boot = {
      kernelParams = ["nohibernate"];
      supportedFilesystems = ["ntfs"];
      loader = {
        efi.canTouchEfiVariables = true;
        grub = {
          device = "nodev";
          efiSupport = true;
          enable = true;
          configurationLimit = 3;
        };
        timeout = 1;
      };
    };
    services.btrfs.autoScrub.enable = true;
    nix.distributedBuildsOrion.enable = true;
    programs.appimage = {
      enable = true;
      binfmt = true;
    };
    programs.sccacheClient.enable = true;
    zramSwap = {
      enable = true;
      algorithm = "zstd";
      memoryPercent = 25;
    };
    system.autoUpgrade.enable = false;
    services.openssh.enable = true;
    users.users.${flakeConfig.username}.openssh.authorizedKeys.keys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHzKv0yi/MC6TpRB3w2BAGYJw1gELHQSJuna9r8d0j8/"
    ];
  };
}
