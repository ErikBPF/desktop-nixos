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
    && (unit.serviceConfig.PrivateMounts or false)
    && (unit.serviceConfig.RuntimeDirectory or "") == "kepler-etcd-${node}"
    && builtins.length (unit.serviceConfig.ExecStart or []) == 2
    && builtins.any (share: share.tag == "etcd-snap" && share.source == "/run/kepler-etcd-${node}")
    config.microvm.vms.${node}.config.config.microvm.shares
    && !unit.restartIfChanged;
in
  assert builtins.all guarded ["cp-1" "cp-2" "cp-3"];
  assert !guarded "w-1";
  assert builtins.match ".*k3s-etcd-snapshots.*" services.k3s-cluster-token.script == null;
  assert config.systemd.timers.kepler-storage.wantedBy == ["timers.target"]; "Kepler storage ordering verified"
