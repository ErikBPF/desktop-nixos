{
  config,
  inputs,
  ...
}: {
  flake.modules.nixos.profile-disko = {
    imports = [
      inputs.disko.nixosModules.disko
      config.flake.modules.nixos.first-boot
    ];
  };

  flake.modules.nixos.first-boot = {
    lib,
    pkgs,
    ...
  }: let
    inherit (config) username;
    homeDir = "/home/${username}";
  in {
    # Distribute sops age key from staging path to user home
    system.activationScripts.distributeSopsKey = {
      text = ''
        STAGING="/var/lib/sops-staging/age-keys.txt"
        TARGET="${homeDir}/.config/sops/age/keys.txt"
        SYSTEM_TARGET="/var/lib/sops-nix/key.txt"
        install -d -m 0700 "$(dirname "$SYSTEM_TARGET")"
        if [ -s "$STAGING" ]; then
          install -m 0600 "$STAGING" "$SYSTEM_TARGET"
        elif [ ! -s "$SYSTEM_TARGET" ] && [ -s "$TARGET" ]; then
          install -m 0600 "$TARGET" "$SYSTEM_TARGET"
        fi
        # Copy from staging if target doesn't exist yet
        if [ -f "$STAGING" ] && [ ! -f "$TARGET" ]; then
          mkdir -p "$(dirname "$TARGET")"
          cp "$STAGING" "$TARGET"
        fi
        # Clean up staging after copy
        if [ -f "$STAGING" ] && [ -f "$TARGET" ] && [ -f "$SYSTEM_TARGET" ]; then
          rm "$STAGING"
        fi
        if [ -f "$SYSTEM_TARGET" ]; then
          chown root:root "$SYSTEM_TARGET"
          chmod 600 "$SYSTEM_TARGET"
        fi
        # Always fix ownership (handles nixos-install leaving root-owned files)
        if [ -f "$TARGET" ]; then
          chown -R ${username}:users "${homeDir}/.config/sops" 2>/dev/null || true
          chmod 600 "$TARGET"
        fi
      '';
      deps = ["specialfs"];
    };
    system.activationScripts.setupSecrets.deps = lib.mkAfter ["distributeSopsKey"];
    system.activationScripts.setupSecretsForUsers.deps = lib.mkAfter ["distributeSopsKey"];

    # Fix home directory ownership (extra-files leaves root-owned dirs)
    system.activationScripts.fixHomePermissions = {
      text = ''
        chown ${username}:users ${homeDir}/.config 2>/dev/null || true
      '';
      deps = ["users"];
    };

    # Home-manager retry on failure (first boot race condition)
    systemd.services."home-manager-${username}" = {
      serviceConfig = {
        Restart = lib.mkDefault "on-failure";
        RestartSec = lib.mkDefault "5s";
      };
      unitConfig = {
        StartLimitIntervalSec = lib.mkDefault 120;
        StartLimitBurst = lib.mkDefault 5;
      };
    };

    # Re-run sops decryption after SSH host keys are generated on first boot.
    # sops-nix activation fails during nixos-install because host keys don't exist yet.
    # This oneshot runs once after sshd generates keys, re-activates sops, then restarts
    # any services that depend on decrypted secrets.
    systemd.services.sops-first-boot = {
      description = "Re-run sops decryption after first-boot SSH key generation";
      wantedBy = ["multi-user.target"];
      after = ["sshd.service"];
      requires = ["sshd.service"];
      unitConfig.ConditionPathExists = "!/var/lib/sops-first-boot-complete";
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "/run/current-system/activate";
        ExecStartPost = let
          restartSecretConsumers = pkgs.writeShellScript "restart-first-boot-secret-consumers" ''
            systemctl restart tailscaled-autoconnect.service || true
            touch /var/lib/sops-first-boot-complete
          '';
        in "${restartSecretConsumers}";
      };
    };
  };
}
