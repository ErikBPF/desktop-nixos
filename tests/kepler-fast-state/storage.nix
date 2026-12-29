let
  config = (builtins.getFlake (toString ../..)).nixosConfigurations.kepler.config;
  services = config.systemd.services;
  guests = config.microvm.vms;
  cp = guests.cp-1.config.config;
  names = ["cp-1" "w-1" "w-2" "w-3"];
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
  assert builtins.attrNames guests == names;
  assert config.fileSystems."/fast/microvms".device == "fast-pool/kepler-vms16";
  assert guarded "cp-1";
  assert cp.services.k3s.serverAddr == "" && !cp.services.k3s.clusterInit;
  assert builtins.match ".*etcd/member/snap/db.*" cp.systemd.services.k3s.preStart != null;
  assert builtins.match ".*etcd/member/wal/.*" cp.systemd.services.k3s.preStart != null;
  assert builtins.all (n: guests.${n}.config.config.services.k3s.serverAddr == "https://10.250.0.1:6443") ["w-1" "w-2" "w-3"];
  assert builtins.all (n: builtins.elem "kepler-vm-storage@${n}.service" services."install-microvm-${n}".requires) names;
  assert builtins.elem "kepler-vm-storage@%i.service" services."microvm@".requires;
  assert builtins.match ".*w-3.*" services."kepler-vm-storage@cp-1".script == null;
  assert !guarded "w-1";
  assert builtins.match ".*k3s-etcd-snapshots.*" services.k3s-cluster-token.script == null;
  assert config.systemd.timers.kepler-storage.wantedBy == ["timers.target"]; "Kepler storage ordering verified"
