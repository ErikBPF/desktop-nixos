_: {
  flake.modules.nixos.containers = {pkgs, ...}: {
    virtualisation.docker.enable = false;

    virtualisation.podman = {
      enable = true;
      dockerCompat = true;
      # dockerSocket.enable intentionally omitted (conflicts with dockerCompat)
      autoPrune = {
        enable = true;
        dates = "weekly";
      };
    };
    # systemd 262 defaults user units to OOMScoreAdjust=200. The rootless
    # Podman API service inherits it, containers created through its Docker
    # socket inherit it, and crun then cannot apply it on exec: every
    # healthcheck and Ofelia job fails with `write to /proc/self/oom_score_adj:
    # Permission denied`. Podman's documented default is 0.
    systemd.user.services.podman.serviceConfig.OOMScoreAdjust = 0;
    environment.systemPackages = with pkgs; [
      podman-compose
    ];
  };
}
