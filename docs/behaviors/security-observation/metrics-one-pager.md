# Security observation metrics

> lets only do scanning and monitoring for now. No actual behavior change

> continue

## Outcome and boundaries

Publish bounded gauges from the ten existing reports so operators can detect
a stalled collector or a change in findings. No new log readers, credentials,
backups, webhooks or access grants. The exporter passes only fixed labels,
counts, health and timestamps to the existing Alloy textfile collector.
The host account controls Kepler's spool. These gauges cannot prove integrity
against a compromised collector or account.

Kepler exports four daily and four history results after each corresponding
[scheduled service](../../reference/repository-scan.md#kepler-recurring-reports).
The previous good ClamAV result cannot mask a failed attempt. If a service
cannot write its receipt, the previous timestamp ages out. Gitleaks directory
mode cannot attest complete coverage. Its unreviewed count is separate from
collection health. Private Servarr's local ref still needs manual comparison.

Discovery reads only the two root-owned aggregate reports every five minutes.
Harbor uses file modification time. Expired, due or unknown expiry needs
attention. A never-expiring robot remains visible. OpenBao reports the window
end and marks errors or policy changes unhealthy. A quiet window omits event
counts. It cannot establish log delivery or AppRole lifetime.

## Rollout and recovery

Upgrade the standalone Kepler package using the linked procedure. Run its
packaged ExecStopPost command once per cadence with the existing state
directory to seed metrics without repeating a scan. On Discovery build the
standalone package with the host's pinned package set.

```sh
nix build --out-link ./discovery-metrics-result --impure --expr '
  let f = builtins.getFlake (toString ./.);
  in import ./scripts/discovery-metrics.nix { inherit (f.nixosConfigurations.discovery) pkgs; }'
```

Keep the closure rooted on Discovery. Link the service and timer from its
package root into the system manager and enable only discovery-metrics.timer.
The publisher requires a root-owned 0755 textfile directory. If this changes,
stop and review ownership. Never grant the service new permissions.

Verify eight Kepler and two Discovery series in Prometheus for each of
`homelab_observation_healthy` and `homelab_observation_timestamp_seconds`
before enabling Grafana alerts.

To roll back deployed alerts, keep publishing while GitOps replaces the
observation rules with `deleteRules` tombstones for org 1. Follow the
retirement procedure in `homelab-gitops/docs/alerting.md`. Verify that both
`security-observation-unhealthy` and `security-observation-growth` are absent
from Grafana's live rule inventory. If verification fails, keep publishing.

After confirming removal, disable the Discovery timer, restore the previous
Kepler package and remove only `repository_daily.prom`, `repository_history.prom`
and `discovery.prom` from their respective spools.

## Evidence

Missing exporter, swapped reports and unsafe spool fixtures failed before
implementation or repair. The repository scanner tests, Discovery fixtures,
promtool checks, local Nix builds and systemd verification passed. Read-only
rendering of existing reports produced ten healthy results. The deployed
Discovery directory was root-owned, so review removed the initial user switch
and both capability grants. Live publishing and notification delivery remain
unverified.

Review of eee20cf exposed a missing daily Gitleaks count when the ClamAV
result was absent. The regression fixture failed before the fix. Independent
validation now keeps two unreviewed matches visible with health zero. All 26
repository tests passed after the change.
