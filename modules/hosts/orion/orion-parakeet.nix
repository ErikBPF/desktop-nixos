_: {
  flake.modules.nixos.orion-parakeet = {pkgs, ...}: let
    parakeet = pkgs.callPackage ../../packages/_parakeet-cpp.nix {};
  in {
    # Kepler measured 7.7 GiB VRAM for all five models. Verify co-residency on Orion.
    systemd.services.parakeet-server = {
      description = "Parakeet.cpp ASR server (Vulkan)";
      wantedBy = ["multi-user.target"];
      environment.PARAKEET_DEVICE = "Vulkan0";
      # Vulkan keeps its shader cache under $HOME/.cache; ProtectHome blocks
      # the real home, so point HOME at a unit-private writable directory.
      environment.HOME = "/var/lib/parakeet";
      unitConfig.RequiresMountsFor = "/opt/models";
      serviceConfig = {
        User = "erik";
        StateDirectory = "parakeet";
        StateDirectoryMode = "0700";
        Group = "users";
        ExecStart = "${parakeet}/bin/parakeet-server --model /opt/models/parakeet-cpp/tdt-0.6b-v3-f16.gguf --host 0.0.0.0 --port 9001";
        Restart = "always";
        RestartSec = 3;
        # /dev/dri access for the AMD GPU.
        SupplementaryGroups = ["video" "render"];
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        ReadOnlyPaths = ["/opt/models"];
        ProtectKernelTunables = true;
        ProtectControlGroups = true;
      };
    };
  };
}
