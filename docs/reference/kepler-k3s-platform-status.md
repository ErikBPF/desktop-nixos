# kepler k3s platform — implementation status

As-built snapshot of the kepler Kubernetes platform: the k3s cluster (NixOS
microvms, this repo) plus the GitOps workloads (`homelab-gitops` sister repo,
servarr-style — **not** Nix-deployed). Pairs with the two design docs:
[`implemented/2026-06-19-kepler-k3s-microvm-cluster.md`](../implemented/2026-06-19-kepler-k3s-microvm-cluster.md)
(the cluster) and
[`implemented/2026-06-20-cluster-homelab-gitops.md`](../implemented/2026-06-20-cluster-homelab-gitops.md)
(the workloads). Recipes in `justfile` remain the operational source of truth;
this doc explains the shape and tracks what's left.

Last updated: 2026-07-17.

## Topology

```
                    home LAN (192.168.10.0/24)
   .245 ─ apiserver VIP ┐                  ┌─ .250 ─ ingress endpoint
                        │   kepler host    │
                        │  L4 LB (nginx)   │
        ┌───────────────┴──────────────────┴───────────────┐
        │  br-k3s private subnet 10.250.0.0/24 (microvms)   │
        │   cp-1 .11   cp-2 .12   cp-3 .13   (HA etcd)       │
        │   worker-1 .21   worker-2 .22   worker-3 .23       │
        └───────────────────────────────────────────────────┘
                        │ push telemetry (tailnet)
                        ▼
        discovery: Loki :3100 · Prometheus :9090 (remote-write)
```

- **Cluster**: k3s on NixOS microvms (cloud-hypervisor), HA embedded etcd.
  Three control planes at 2 vCPUs and 3 GiB each and three workers at 3 vCPUs
  and 8 GiB each reserve 33 GiB in total. The 15 vCPUs share 12 host threads.
  Kepler sets capacity in `modules/hosts/kepler/default.nix`. The guest units in
  `modules/hosts/kepler/k3s-cluster.nix` give each control plane twice a worker's
  CPU weight under contention within the microVM slice. This does not reserve
  physical cores. Watch etcd leadership, WAL latency and worker pressure.
  Preserve worker names and persistent disks. Local volumes can keep pods
  pending until the owning guest returns. Roll one guest at a time and confirm
  a new boot ID, capacity and workload readiness before continuing.
- **kepler L4 LB** (host nginx stream): `.245:6443` → apiserver; `.250:443` →
  worker NodePort `30444` (Traefik, post-cutover). Host-only config — reloading
  it does **not** bounce the guests.
- **Guests boot from their closure** (`/nix/store` shared ro via virtiofs;
  `root.img` is writable state only). A guest **config** change swaps the
  closure and is applied by **restarting `microvm@<name>`** — i.e. a rolling
  node bounce. Host-only changes (the LB) reload in place.
- **Telemetry is push-based** to discovery over the tailnet (ACL-gated). Pods
  can't resolve MagicDNS, so agents target discovery's raw tailnet IP.

## Implemented

### Cluster (this repo — `k3s-cluster.nix`)

- HA 3-CP + 3-worker microvm cluster, staggered boot ordering
  (`microvm@` After-chains) so etcd forms cleanly.
- `br_netfilter` + bridge-nf sysctls; networkd kept off the CNI interfaces
  (cni0/flannel/veth/cali/vxlan unmanaged) so pod networking survives the
  static-IP setup.
- NAT egress for the private subnet via kepler; guest firewalls off (isolated
  subnet, only `.245`/`.250` exposed via the LB).
- Per-CP embedded-etcd **snapshots** to a host-backed `/bulk` share (virtiofs).
- `autoDeployCharts` declared on **all** servers (not just cp-1) so the
  helm-install job resolves the static chart whichever apiserver it lands on.
- Single-replica **Alloy** (`alloy-metrics`) in-cluster: KSM + per-node kubelet
  cAdvisor + **Traefik** (`traefik-metrics` svc :9100) → discovery Prometheus.
  Separate Alloy DaemonSet ships pod logs → discovery Loki, label cardinality
  trimmed (drops `pod`, keeps namespace/app/container). Embedded-etcd metrics
  from all three control-plane nodes are scraped on `:2381`; Prometheus target
  health is `up{job="etcd"}`.
- LB ingress upstream cut over from ingress-nginx (`30443`) to **Traefik
  (`30444`)** — host nginx reload, no guest bounce.

### GitOps workloads (`homelab-gitops` — servarr-style, not Nix)

Argo CD app-of-apps, sync-waves, thin Helm wrapper charts. Live recovery proof
on 2026-07-15: all 12 applications were reachable; ESO was Healthy, its
`ClusterSecretStore` was Ready, and the demo pod was Running/Ready after its
Vault-backed secret synchronized. Argo health can briefly show Progressing or
OutOfSync while post-reboot controllers refresh.

| App | Role |
|-----|------|
| `argocd` | GitOps controller (app-of-apps root) |
| `external-secrets` | ESO → Vault@discovery via dedicated AppRole; bootstrap Secret is reconciled from sops |
| `csi-driver-nfs` | `nfs-fast` + `nfs-slow` storage classes |
| `traefik` | **Default** IngressClass (post-cutover), NodePort 30444/30081 |
| `keda` | Cron `ScaledObject` scale-to-zero |
| `jaeger` + `otel-collector` | Tracing backend + collector |
| `trace-demo` | telemetrygen trace producer |
| `kube-state-metrics` | Cluster-object metrics |
| `alloy-metrics` | KSM + cAdvisor + Traefik scrape → discovery Prometheus |
| `demo` | Flagship workload; Vault ExternalSecret Ready and pod Running/Ready |
| `root` | App-of-apps parent |

**Historically validated end-to-end before the latest cluster rebuild:**

- Vault auto-unseal (kill `vault-0` → re-unsealed ~30 s, ESO reconnects).
- Demo: Vault-sourced env, NFS PVC Bound, ingress 200, KEDA HPA active,
  restricted PodSecurity, NetworkPolicy (default-deny + DNS + ingress).
- **Traefik cutover**: argocd / harbor / demo all 200 through the `.250` LB,
  served by Traefik. Caught + fixed a 502 — demo's NetworkPolicy admitted only
  `ingress-nginx`; widened `allow-ingress` to `{traefik, ingress-nginx}`.

### Supporting (discovery / servarr)

- Prometheus `--storage.tsdb.retention.size=50GB` backstop; Loki `:3100` +
  Prometheus `:9090` (remote-write-receiver) published, tailnet-ACL gated.
- `just kubeconfig-lan` recipe (LAN VIP `.245`).

## Next steps

### Done (2026-06-21)

- **k8s Grafana dashboards** on discovery — `k3s Cluster Health` (KSM+cAdvisor)
  + `Traefik Ingress` (after enabling traefik metrics, no bounce) + `Node
  Exporter Full` (1860). All provisioned + verified. The etcd dashboard was
  deferred at that point and shipped in the 2026-07-15 tranche below.
- **Grafana hardening env** — cookie_secure / cookie_samesite=strict /
  disable_gravatar / allow_sign_up=false live. `secret_key` gated on
  `GRAFANA_SECRET_KEY` landing in `.env.sops`. (`hide_version` is not a real
  Grafana setting — dropped.)
- **ntfy alerting** — disk-fill `predict_linear` rule + ntfy webhook contact
  point + root policy; Prometheus datasource uid pinned to `prometheus`.

### Done (2026-07-15)

- **k3s manifest reconciliation + etcd observability** — the reconciler is
  active on cp-1/2/3; every embedded-etcd endpoint reports a leader; Alloy
  remote-writes three healthy `up{job="etcd"}` series to discovery Prometheus.
  The provisioned Grafana dashboard is `etcd-control-plane`.
- **Argo recovery** — refreshed the admin kubeconfig, reinstalled Argo, replaced
  its orphaned read-only GitHub deploy key, and reconciled the app-of-apps at
  revision `44a4938`.
- **Reproducible bootstrap credentials** — sops owns the read-only Argo deploy
  key and ESO AppRole secret ID. Kepler materializes only those two values into
  a root-only runtime directory; cp-1 receives that directory read-only and a
  timer reconciles the two named Kubernetes Secrets. `just
  test-k3s-bootstrap-recovery` deleted both Secrets and proved automatic
  recreation, `ClusterSecretStore Ready=True`, and a Running/Ready demo pod.
  The boot-race guard waits up to five minutes for sops activation; its next
  cold-boot execution remains the final operational spot-check.

### Deferred — needs a deliberate node bounce (schedule, ideally with orion up)

- **Harbor pull-through mirror** — point k3s nodes at Harbor via
  `registries.yaml`. This is declarative guest config → swaps the guest closure
  → **rolling microvm restart** across the CPs (etcd quorum). Small build, but
  the staggered restart is the real cost; offloading the build to orion makes
  the deploy fast. Not orion-*blocked*, just safer to schedule.
- **Remove idle ingress-nginx** — currently idle on `30443`, kept as a
  one-flip rollback for the Traefik cutover. Removing it from `autoDeployCharts`
  is a guest-config change → same rolling-bounce window. Do it together with the
  mirror change to spend one bounce, not two.

### Needs user action

- **Branch protection** on `homelab-gitops`.
- **etcd restore drill** — exercise a snapshot restore (destructive; explicit
  confirmation).
- **k8up backup target** — pick where cluster backups land.

### Done (2026-07-17)

- **Dependency automation** — fleet Renovate is active. Helm and GitHub Actions
  updates now use PRs gated by `helm template | kubeconform`; current chart
  bumps have landed through that lane.

## Gotchas (learned the hard way)

- **Never deploy the cluster while orion is down via the orion-offload path.**
  The remove-ingress-nginx attempt failed mid-flight *after* stopping the CP
  microvms (build offloaded to a dead orion) → API outage. Recovery was a manual
  staggered CP restart. Build locally (`--option builders ""`) or wait for orion.
- **Host-only vs guest changes**: the LB (host nginx) reloads with no bounce;
  anything in the guest NixOS config (registries, charts, node flags) restarts
  the microvms. **A `switch` restarts *all* changed guests at once — a
  full-cluster bounce, not a graceful one-at-a-time roll** (confirmed
  2026-06-27; the closure is shared, so a fleet-wide change bounces every CP +
  worker together, risking etcd quorum). Plan guest changes for a maintenance
  window and stagger the CP restarts manually if availability matters.
- **ESO CRDs are `v1`** (not `v1beta1`); spell out the server-default fields
  (conversion/decoding/metadata/nullByte/deletion policies) or the
  ExternalSecret sits perpetually OutOfSync.
- **Multi-apiserver chart 404**: the helm-install job hits an arbitrary
  apiserver — the static chart must exist on all servers (`autoDeployCharts` on
  every server role).
- **Argo repo SSH secret**: use a dedicated read-only deploy key, never a
  personal SSH key. Create the Kubernetes Secret from the private-key file;
  heredoc/sed indentation corrupts it. This manual path recovers service but is
  not durable across a cluster rebuild.
- **Pods can't resolve tailnet MagicDNS** → telemetry agents use discovery's raw
  tailnet IP, not the hostname.

## Rolling a capacity change without a host reboot

Run on Kepler. Use `just dry kepler`, inspect the closure, then stage the
reviewed boot profile with `just switch-kepler`. Capture its immutable path
with `profile=$(readlink -f /nix/var/nix/profiles/system)`. Confirm the
selected guest installers refer to the reviewed runners. Do not activate a
different host generation while rolling the guests.

For a live scheduling trial, verify the guest PIDs and use the same weights
as the reviewed configuration. These overrides expire on host reboot.

```bash
for guest in cp-1 cp-2 cp-3 w-1 w-2 w-3; do
  weight=100
  case "$guest" in cp-*) weight=200 ;; esac
  sudo systemctl set-property --runtime "microvm@$guest.service" CPUWeight="$weight"
  group=$(systemctl show -p ControlGroup --value "microvm@$guest.service")
  test "$(cat "/sys/fs/cgroup$group/cpu.weight")" = "$weight" || exit 1
done
```

Return all weights to 100 if the workers regress. Confirm the guest
PIDs did not change. Wait for stable etcd leadership, proposal counters,
K3s process lifetimes and node readiness before proceeding.

Capture node boot IDs, PVC bindings, workload readiness and the existing
runner. Keep the original installation unit for recovery. Cordon a single
worker, then follow the [serial eviction procedure](2026-10-02-cp1-clocksource-canary.md)
for that worker. Skip completed jobs and DaemonSets. Honor disruption budgets,
grace periods and local data. Stop and uncordon if control-plane health changes.

For the selected worker only, run its NixOS installer from the staged profile
in its declared working directory. Verify the script and its runner before use.
It updates the current and toplevel links without changing the root disk.
Use the existing cluster operator context for the restart.

```bash
case "$worker" in w-1|w-2|w-3) ;; *) exit 1 ;; esac
unit="$profile/etc/systemd/system/install-microvm-$worker.service"
installer=$(awk -F= '/^ExecStart=/{print $2}' "$unit" | awk '{print $1}')
case "$installer" in /nix/store/*/bin/install-microvm-"$worker"-start) ;; *) exit 1 ;; esac
(cd "/fast/microvms/$worker" && sudo "$installer") || exit 1
just restart-k3s-worker "$worker"
```

Check a new boot ID, expected capacity, matching current and booted runners,
unchanged peer boot IDs and PVC bindings, and all workloads Ready before
touching another worker. If recovery requires the previous runner, verify
the original installer from the running system still selects it, repeat
the installer and restart steps for that worker only, then correct the
staged configuration before any host reboot.
