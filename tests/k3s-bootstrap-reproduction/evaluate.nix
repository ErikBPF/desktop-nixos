let
  flake = builtins.getFlake (toString ../..);
  config = flake.nixosConfigurations.kepler.config;
  guests = config.microvm.vms;
  cp1 = guests.cp-1.config.config;
in
  assert cp1.services.k3s.package.version == "1.36.7+k3s1";
  assert !cp1.services.k3s.clusterInit;
  assert cp1.services.k3s.serverAddr == "";
  assert cp1.services.k3s.tokenFile == "/tokens/token";
  assert cp1.systemd.services.k3s.wantedBy == ["multi-user.target"];
  assert cp1.systemd.services.k3s.serviceConfig.Restart == "always";
  assert cp1.systemd.services.k3s.serviceConfig.TimeoutStartSec == 0;
  assert !cp1.systemd.services.k3s-bootstrap-secrets.enable;
  assert !cp1.systemd.timers.k3s-bootstrap-secrets.enable;
  assert builtins.all (name: !guests.${name}.restartIfChanged) (builtins.attrNames guests);
  assert builtins.attrNames guests == ["cp-1" "w-1" "w-2" "w-3"]; "CP1_SINGLE_MEMBER_OK"
