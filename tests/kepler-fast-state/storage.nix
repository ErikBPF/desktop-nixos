let
  config = (builtins.getFlake (toString ../..)).nixosConfigurations.kepler.config;
  services = config.systemd.services;
  guarded = node: let
    name = "microvm-virtiofsd@${node}";
    unit = services.${name} or {};
  in
    (unit.overrideStrategy or "")
    == "asDropin"
    && builtins.elem "/bulk" (unit.unitConfig.RequiresMountsFor or [])
    && (unit.serviceConfig.ExecStartPre or []) != []
    && !unit.restartIfChanged;
in
  assert builtins.all guarded ["cp-1" "cp-2" "cp-3"];
  assert !guarded "w-1";
  assert builtins.match ".*k3s-etcd-snapshots.*" services.k3s-cluster-token.script == null;
  assert config.systemd.timers.kepler-storage.wantedBy == ["timers.target"]; "Kepler storage ordering verified"
