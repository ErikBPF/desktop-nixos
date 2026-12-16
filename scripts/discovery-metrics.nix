# Build independently of a host switch. Inputs remain private to their producers.
{pkgs}:
pkgs.runCommand "discovery-metrics" {} ''
  mkdir -p "$out"
  cat > "$out/discovery-metrics.service" <<'EOF'
  [Unit]
  Description=Publish aggregate OpenBao and Harbor observations for Alloy
  ConditionHost=discovery

  [Service]
  Type=oneshot
  ExecStart=${pkgs.python3}/bin/python3 -IB ${./discovery-metrics.py}
  UMask=0077
  CapabilityBoundingSet=
  NoNewPrivileges=yes
  PrivateNetwork=yes
  PrivateTmp=yes
  ProtectSystem=strict
  ProtectHome=yes
  ReadWritePaths=/var/lib/node-exporter-textfile
  TimeoutStartSec=30
  EOF
  cat > "$out/discovery-metrics.timer" <<'EOF'
  [Unit]
  Description=Refresh Discovery observation metrics

  [Timer]
  OnBootSec=2min
  OnUnitActiveSec=5min

  [Install]
  WantedBy=timers.target
  EOF
''
