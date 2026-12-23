let
  flake = builtins.getFlake (toString ../.);
  discovery = flake.nixosConfigurations.discovery.config;
  orion = flake.nixosConfigurations.orion.config;
  safe = name:
    discovery.systemd.timers.${name}.timerConfig.Persistent
    && discovery.systemd.services.${name}.serviceConfig.Type == "oneshot";
  user = orion.users.users.svc-discovery-orion-pgbackup;
in
  assert safe "postgres-copy-media";
  assert safe "postgres-copy-orion";
  assert safe "postgres-rehearsal";
  assert user.isSystemUser && !user.createHome;
  assert builtins.all (k: builtins.match "restrict,command=.*" k != null) user.openssh.authorizedKeys.keys; "POSTGRES_PROTECTION_OK"
