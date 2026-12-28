# Stable k3s cluster on kepler — each node a NixOS MicroVM.
# See docs/proposals/2026-06-19-kepler-k3s-microvm-cluster.md.
#
# One existing embedded-etcd server and three workers behind Kepler's L4 proxy.
# The guest must never silently form a fresh SQLite cluster.
#
# Plumbing proven in stage 1: cloud-hypervisor + virtiofs /nix + private br-k3s
# bridge + k3s offline from baked airgap images (cp-1 Ready on real hardware).
#
# Gated behind `kepler.k3s.enable`. ⚠ Uses systemd-networkd — deploy supervised.
{
  self,
  inputs,
  config,
  ...
}: let
  fleetUser = config.username; # flake-parts top-level options (meta.nix)
  inherit (config) domain;
in {
  flake.modules.nixos.kepler-k3s-cluster = {
    config,
    lib,
    pkgs,
    ...
  }: let
    cfg = config.kepler.k3s;
    mkK3sNode = import ../../services/_k3s-node.nix;

    subnet = "10.250.0";
    hostIp = "${subnet}.1"; # kepler on br-k3s = cluster gateway + LB registration

    # LAN-published endpoints, fronted by kepler's L4 LB (RFC §5.3).
    apiVip = "192.168.10.245"; # admin / kubectl
    ingressVip = "192.168.10.250"; # ingress (backend = Traefik NodePort, 4c)

    tokenDir = "/var/lib/k3s-cluster";
    bootstrapDir = "/run/k3s-bootstrap";
    sopsFile = self + "/secrets/sops/secrets.yaml";
    vaultLanes = ["platform" "homelab" "home-services"];
    laneSecretName = lane: field: "k3s-bootstrap-vault-approle-${lane}-${field}-id";
    laneSecretKey = lane: field: "k3s_bootstrap/vault_approle_${lib.replaceStrings ["-"] ["_"] lane}_${field}_id";
    laneSecretAttrs = lib.listToAttrs (lib.concatMap (lane:
        map (field:
          lib.nameValuePair (laneSecretName lane field) {
            inherit sopsFile;
            key = laneSecretKey lane field;
            mode = "0400";
          }) ["role" "secret"])
      vaultLanes);
    laneSecretsReady =
      lib.concatMapStrings (lane: " && test -s ${config.sops.secrets.${laneSecretName lane "role"}.path} && test -s ${config.sops.secrets.${laneSecretName lane "secret"}.path}")
      vaultLanes;
    laneMaterialize =
      lib.concatMapStringsSep "\n" (lane: ''
        install -m 0400 ${config.sops.secrets.${laneSecretName lane "role"}.path} \
          ${bootstrapDir}/vault_approle_${lane}_role_id
        install -m 0400 ${config.sops.secrets.${laneSecretName lane "secret"}.path} \
          ${bootstrapDir}/vault_approle_${lane}_secret_id
      '')
      vaultLanes;

    snapshotRuntime = name: "kepler-etcd-${name}";

    # Fleet observability: ship cluster pod logs to discovery's Loki — the same
    # sink the host Alloy uses, but addressed by raw tailnet IP, not MagicDNS:
    # pods aren't tailnet members so "discovery" doesn't resolve in-cluster (the
    # host Alloy in modules/services/alloy.nix uses the name). Keep the IP in sync.
    clusterLokiUrl = "http://loki-gateway.monitoring.svc.cluster.local/loki/api/v1/push";
    clusterName = "homelab";

    # In-cluster Alloy DaemonSet config: tail pod logs via the k8s API (not host
    # files → no hostPath, stays PodSecurity-baseline clean) and forward to Loki,
    # keeping only this node's pods (DaemonSet → one Alloy per node).
    alloyConfig = ''
      discovery.kubernetes "pods" {
        role = "pod"
      }

      discovery.relabel "pod_logs" {
        targets = discovery.kubernetes.pods.targets
        // NODE_NAME from the downward API (alloy.extraEnv) — keep local pods only.
        rule {
          source_labels = ["__meta_kubernetes_pod_node_name"]
          regex         = sys.env("NODE_NAME")
          action        = "keep"
        }
        rule {
          source_labels = ["__meta_kubernetes_namespace"]
          target_label  = "namespace"
        }
        // Stream labels stay low-cardinality: namespace, app, container. Pod name
        // is deliberately NOT a label — its per-restart ReplicaSet hash mints a new
        // Loki stream every restart (cardinality blowup; telemetry RFC §1). Filter
        // by namespace/container + line content; promote to structured metadata if
        // per-pod querying is ever needed.
        rule {
          source_labels = ["__meta_kubernetes_pod_label_app_kubernetes_io_name"]
          target_label  = "app"
        }
        rule {
          source_labels = ["__meta_kubernetes_pod_container_name"]
          target_label  = "container"
        }
      }

      loki.source.kubernetes "pods" {
        targets    = discovery.relabel.pod_logs.output
        forward_to = [loki.write.discovery.receiver]
      }

      loki.write "discovery" {
        endpoint {
          url = "${clusterLokiUrl}"
        }
        external_labels = { "cluster" = "${clusterName}" }
      }
    '';

    # Reuse the fleet authorized key (user.nix) rather than a 3rd hardcoded copy —
    # guest root login trusts the same key.
    sshKeys = config.users.users.${fleetUser}.openssh.authorizedKeys.keys;

    # --- topology -----------------------------------------------------------
    # Retain the existing server identity and all worker-local claims.
    storage = "${pkgs.python3}/bin/python3 ${./_storage.py}";
    cpNames = ["cp-1"];
    workerNames = map (n: "w-${toString n}") (lib.range 1 cfg.workerCount);
    allNames = cpNames ++ workerNames;
    addressOf = name: (nodeSpec name).nodeIp;

    cpIndex = name: lib.toInt (lib.removePrefix "cp-" name); # 1..3
    workerIndex = name: lib.toInt (lib.removePrefix "w-" name); # 1..N

    # Per-node spec, derived from the name with new disks provisioned before scaling.
    nodeSpec = name:
      if lib.hasPrefix "cp-" name
      then let
        i = cpIndex name;
      in {
        role = "server";
        # Tainted (NoSchedule), not headless: CPs run the agent (kube-proxy/flannel)
        # so the apiserver can reach in-cluster Services — required for admission
        # webhooks (ingress-nginx), aggregated APIs (metrics-server), and namespace
        # deletion. The taint still keeps workloads on workers; CP-node pod
        # networking works via the networkd-leaves-CNI fix (§mkGuest).
        controlPlane = true;
        clusterInit = i == 1;
        serverAddr = null;
        # apiserver cert must cover the LB + LAN admin addresses + the admin
        # domain (kubectl via k8s.${domain} -> discovery stream-proxy).
        tlsSan = [hostIp apiVip "k8s.${domain}"];
        nodeIp = "${subnet}.${toString (10 + i)}"; # .11 .12 .13
        cid = 10 + i;
        mac = "02:00:00:00:fa:0${toString i}";
        # etcd is memory + fsync sensitive; 2G/1vcpu flapped under sync load
        # (grill §3), so 4G/2vcpu was the established headroom point. 2vcpu/3G
        # is a deliberate, monitored deviation — watch cp-* memory and etcd
        # fsync latency after rollout and revert to 4096 if it flaps. The
        # server is now the sole API backend.
        vcpu = 2;
        mem = 3072;
        disk = 32768;
      }
      else let
        i = workerIndex name;
      in {
        role = "agent";
        controlPlane = false;
        tlsSan = []; # agents don't serve the apiserver
        clusterInit = false;
        serverAddr = "https://${hostIp}:6443"; # join via the LB
        nodeIp = "${subnet}.${toString (20 + i)}"; # .21 .22 ...
        cid = 20 + i;
        mac = "02:00:00:00:fb:0${toString i}";
        vcpu = cfg.workerVcpu;
        mem = cfg.workerMem;
        disk = 131072;
      };

    mkGuest = name: let
      s = nodeSpec name;
    in {
      # Keep the guests on the host's already-running 7.2 kernel baseline.
      boot.kernelPackages = config.boot.kernelPackages;
      # The cp-1 canary passed after the October 2 timer/RCU stall.
      # See docs/reference/2026-10-02-cp1-clocksource-canary.md.
      boot.kernelParams = ["clocksource=kvm-clock"];

      imports =
        [
          (mkK3sNode {
            inherit (s) role nodeIp clusterInit serverAddr controlPlane tlsSan;
            tokenFile = "/tokens/token";
            etcdSnapshotDir =
              if s.controlPlane
              then "/etcd-snapshots"
              else null;
          })
        ]
        # Platform baseline — declared on ALL servers. NixOS bakes the chart as a
        # STATIC tarball in each server's /static/charts; the helm-install job hits
        # an arbitrary apiserver, so the tarball must exist on every server or
        # upgrades 404 (a clusterInit-only chart installs once, then can never
        # upgrade). Identical Nix manifests across servers = no conflict (k3s only
        # warns about *manual* drift). RFC §5.9 / §13.
        ++ lib.optional (s.role == "server") {
          services.k3s.manifests.coredns-private-zone.content = {
            apiVersion = "v1";
            kind = "ConfigMap";
            metadata = {
              name = "coredns-custom";
              namespace = "kube-system";
            };
            data."homelab.server" = ''
              homelab.pastelariadev.com:53 {
                cache 30
                forward . 192.168.10.210
              }
            '';
            # The `.k8s` zone (argocd, cognee, demo) resolves on the LAN but
            # NXDOMAINs in-cluster without this, so pods cannot reach those
            # ingresses by name. Same forwarder, same private zone.
            data."k8s.server" = ''
              k8s.pastelariadev.com:53 {
                cache 30
                forward . 192.168.10.210
              }
            '';
          };

          services.k3s.autoDeployCharts = {
            # ingress-nginx removed (RFC §14 cutover complete) — Traefik is the
            # default IngressClass, the kepler LB fronts its NodePort (30444), and
            # all ingresses are traefik-class. Traefik itself is deployed by Argo.

            # Grafana Alloy DaemonSet → ships pod logs to discovery's Loki.
            # repo mode (not `package`): a baked static chart lands only on cp-1's
            # /static/charts, but the helm-install job hits any of the 3 apiservers
            # → 404 on cp-2/cp-3. helm-controller pulls from the repo index at job
            # time (NAT egress resolves the GitHub-release tgz), like ingress-nginx.
            alloy = {
              name = "alloy";
              repo = "https://grafana.github.io/helm-charts";
              version = "1.11.1";
              hash = "sha256-zEzUiohcBw/ospKZcVUoUjdcEektlfxjN9DD+id6xXU=";
              targetNamespace = "monitoring";
              createNamespace = true;
              values = {
                image = {
                  registry = "harbor.homelab.${domain}";
                  repository = "dockerhub/grafana/alloy";
                  tag = "v1.18.1";
                  digest = "sha256:0f4434c92b3e6cdac38bb129b344e1790c246f7b6e2eaffcc16a5fa363240e33";
                };
                configReloader.image = {
                  registry = "harbor.homelab.${domain}";
                  repository = "quay/prometheus-operator/prometheus-config-reloader";
                  tag = "v0.91.0";
                  digest = "sha256:7d9e4eea5f1139e602508871f422b0116c60e87c662f3dcd234d5ab60cd0d8c1";
                };
                controller = {
                  type = "daemonset";
                  # Run on every node incl. the NoSchedule-tainted control planes,
                  # so CP-scheduled pod logs are captured too (a log collector
                  # should tolerate all taints).
                  tolerations = [{operator = "Exists";}];
                };
                alloy = {
                  configMap.content = alloyConfig;
                  # Node name for the per-node log-keep filter (downward API).
                  extraEnv = [
                    {
                      name = "NODE_NAME";
                      valueFrom.fieldRef.fieldPath = "spec.nodeName";
                    }
                  ];
                  # API-based log tailing → no /var/log host mount needed.
                  mounts.varlog = false;
                  resources.requests = {
                    cpu = "50m";
                    memory = "128Mi";
                  };
                };
              };
            };
          };
        };

      microvm = {
        hypervisor = "cloud-hypervisor";
        inherit (s) vcpu mem;
        vsock.cid = s.cid; # systemd-notify readiness over vsock
        interfaces = [
          {
            type = "tap";
            id = "vm-k3s-${name}"; # matched into br-k3s by the host (21-k3s-tap)
            inherit (s) mac;
          }
        ];
        shares =
          [
            {
              tag = "ro-store";
              source = "/nix/store";
              mountPoint = "/nix/.ro-store";
              proto = "virtiofs";
            }
            {
              tag = "k3s-token";
              source = tokenDir;
              mountPoint = "/tokens";
              proto = "virtiofs";
            }
            {
              tag = "harbor-reader";
              source = "/run/harbor-reader";
              mountPoint = "/run/harbor-reader";
              proto = "virtiofs";
              readOnly = true;
            }
          ]
          # CP nodes write embedded-etcd snapshots to a host-backed /bulk subdir.
          ++ lib.optional s.controlPlane {
            tag = "etcd-snap";
            source = "/run/${snapshotRuntime name}";
            mountPoint = "/etcd-snapshots";
            proto = "virtiofs";
          }
          ++ lib.optional s.clusterInit {
            tag = "k3s-bootstrap";
            source = bootstrapDir;
            mountPoint = bootstrapDir;
            proto = "virtiofs";
            readOnly = true;
          };
        volumes = [
          {
            image = "root.img"; # relative to /var/lib/microvms/${name}
            mountPoint = "/";
            size = s.disk;
          }
        ];
      };

      # Single NIC on the private subnet, static. Gateway is kepler.
      systemd.network.enable = true;
      systemd.network.networks."10-cluster" = {
        # Match only the real NIC, not k8s/CNI interfaces (see 99-k8s-unmanaged).
        matchConfig.Type = "ether";
        matchConfig.Kind = "!*"; # exclude virtual devices (bridges/veth/vxlan)
        networkConfig = {
          Address = "${s.nodeIp}/24";
          Gateway = hostIp;
          DHCP = "no";
        };
      };
      # CRITICAL: stop systemd-networkd from managing k3s's CNI interfaces. With
      # networkd enabled (for the static IP), it otherwise grabs cni0/veth*/flannel*
      # and breaks pod networking — cni0 goes down → "no route to host" kubelet->pod
      # and pod->service timeouts. (microvm docs warn about this for Docker veths.)
      systemd.network.networks."99-k8s-unmanaged" = {
        matchConfig.Name = ["cni0" "flannel*" "veth*" "cali*" "vxlan*" "kube-*"];
        linkConfig.Unmanaged = "yes";
      };

      # Disable the guest firewall: the nodes sit on an isolated private subnet
      # behind kepler (only .245/.250 are ever exposed, via the LB). This avoids
      # enumerating every k3s intra-cluster port (etcd/kubelet/flannel) per node.
      # Pod-level isolation is k8s NetworkPolicy (default-deny baseline), not the
      # node firewall.
      networking.firewall.enable = false;
      # Pods inherit CoreDNS -> guest resolv.conf. AdGuard owns the private
      # homelab zone; public resolvers are transport-failure fallbacks only.
      networking.nameservers = ["192.168.10.210" "1.1.1.1" "9.9.9.9"];
      boot.kernel.sysctl."vm.max_map_count" = 262144;

      # Pull docker.io through the Harbor pull-through cache on discovery
      # (off-cluster, so no self-hosting deadlock). Upstream is a fallback
      # endpoint — if Harbor is unreachable, containerd falls through to Docker
      # Hub, so an outage degrades (no cache) rather than breaks pulls. Nodes
      # can't resolve discovery's SWAG hostname via fleet DNS, so pin it to
      # discovery's LAN IP (reached from the private subnet via kepler's NAT).
      networking.hosts."192.168.10.210" = ["harbor.homelab.${domain}"];
      services.k3s.extraFlags = ["--private-registry=/run/harbor-reader/registries.yaml"];
      # Existing embedded etcd only. A missing disk must not initialize SQLite.
      services.k3s.clusterInit = lib.mkIf s.controlPlane (lib.mkForce false);
      systemd.services.k3s = lib.mkIf s.controlPlane {
        unitConfig.ConditionPathExists = "!/var/lib/rancher/k3s/server/maintenance";
        preStart = lib.mkBefore ''
          test -s /var/lib/rancher/k3s/server/db/etcd/member/snap/db
          set -- /var/lib/rancher/k3s/server/db/etcd/member/wal/*.wal
          test -s "$1"
        '';
      };

      # SSH for admin / kubectl over the bridge (ssh -A kepler; ssh root@<nodeIp>).
      services.openssh.enable = true;
      users.users.root.openssh.authorizedKeys.keys = sshKeys;

      # Bootstrap-only credentials cross the host/guest boundary through a
      # dedicated read-only share. The guest gets neither the fleet age key nor
      # the rest of /run/secrets. A timer repairs deletion and picks up rotation
      # without bouncing the control plane.
      systemd.services.k3s-bootstrap-secrets = lib.mkIf s.clusterInit {
        enable = lib.mkIf (name == "cp-1") false;
        description = "Reconcile Argo and ESO bootstrap credentials";
        wantedBy = ["multi-user.target"];
        after = ["k3s.service"];
        serviceConfig = {
          # Reconciliation must not undo an operator's K3s maintenance stop.
          ExecCondition = "${pkgs.systemd}/bin/systemctl is-active --quiet k3s.service";
          Type = "oneshot";
          UMask = "0077";
          NoNewPrivileges = true;
          PrivateTmp = true;
          ProtectHome = true;
          ProtectSystem = "strict";
          RestrictAddressFamilies = ["AF_INET" "AF_INET6" "AF_UNIX"];
          CapabilityBoundingSet = "";
        };
        path = [pkgs.k3s pkgs.coreutils];
        script = ''
          set -euo pipefail
          repo_key=${bootstrapDir}/argocd_repo_ssh_key
          approle_id=${bootstrapDir}/vault_approle_secret_id
          test -s "$repo_key"
          test -s "$approle_id"
          for lane in platform homelab home-services; do
            test -s "${bootstrapDir}/vault_approle_''${lane}_role_id"
            test -s "${bootstrapDir}/vault_approle_''${lane}_secret_id"
          done

          ready=0
          for _ in $(seq 60); do
            if k3s kubectl get --raw /readyz >/dev/null 2>&1; then
              ready=1
              break
            fi
            sleep 5
          done
          if [ "$ready" -ne 1 ]; then
            echo "apiserver not ready; bootstrap credentials not reconciled" >&2
            exit 1
          fi

          for namespace in argocd external-secrets; do
            k3s kubectl create namespace "$namespace" --dry-run=client -o yaml \
              | k3s kubectl apply -f - >/dev/null
          done

          k3s kubectl -n argocd create secret generic homelab-gitops-repo \
            --from-literal=type=git \
            --from-literal=url=ssh://git@ssh.github.com:443/ErikBPF/homelab-gitops.git \
            --from-literal=name=homelab-gitops \
            --from-file=sshPrivateKey="$repo_key" \
            --dry-run=client -o yaml \
            | k3s kubectl apply -f - >/dev/null
          k3s kubectl -n argocd label secret homelab-gitops-repo \
            argocd.argoproj.io/secret-type=repository --overwrite >/dev/null

          k3s kubectl -n external-secrets create secret generic vault-approle \
            --from-file=secret_id="$approle_id" \
            --dry-run=client -o yaml \
            | k3s kubectl apply -f - >/dev/null

          for lane in platform homelab home-services; do
            k3s kubectl -n external-secrets create secret generic "vault-approle-$lane" \
              --from-file=role_id="${bootstrapDir}/vault_approle_''${lane}_role_id" \
              --from-file=secret_id="${bootstrapDir}/vault_approle_''${lane}_secret_id" \
              --dry-run=client -o yaml \
              | k3s kubectl apply -f - >/dev/null
          done

          echo "bootstrap credentials reconciled: Argo repository and four ESO AppRoles"
        '';
      };
      systemd.timers.k3s-bootstrap-secrets = lib.mkIf s.clusterInit {
        enable = lib.mkIf (name == "cp-1") false;
        wantedBy = ["timers.target"];
        timerConfig = {
          OnBootSec = "30s";
          OnUnitActiveSec = "15m";
          Unit = "k3s-bootstrap-secrets.service";
        };
      };

      system.stateVersion = "25.11";
    };
  in {
    imports = [inputs.microvm.nixosModules.host];

    options.kepler.k3s = {
      enable = lib.mkEnableOption "stable k3s cluster (microvm nodes) on kepler";
      workerCount = lib.mkOption {
        type = lib.types.int;
        default = 2;
        description = "Number of worker (agent) microvm nodes. Before raising the count, run scripts/kepler-new-worker.sh for each new guest.";
      };
      workerMem = lib.mkOption {
        type = lib.types.int;
        default = 10240;
        description = "RAM (MiB) per worker.";
      };
      workerVcpu = lib.mkOption {
        type = lib.types.int;
        default = 2;
      };
    };

    config = lib.mkIf cfg.enable {
      # Private bridge; kepler is the gateway (no physical NIC enslaved → invisible
      # to the LAN, RFC §5.3). enp5s0 DHCP is rendered to networkd from the legacy
      # option, so LAN/SSH is preserved. ⚠ supervised deploy.
      networking.useNetworkd = true;

      systemd.network = {
        netdevs."20-br-k3s".netdevConfig = {
          Name = "br-k3s";
          Kind = "bridge";
        };
        networks."20-br-k3s" = {
          matchConfig.Name = "br-k3s";
          address = ["${hostIp}/24"];
          linkConfig.RequiredForOnline = "no";
        };
        networks."21-k3s-tap" = {
          matchConfig.Name = "vm-k3s-*";
          networkConfig.Bridge = "br-k3s";
          linkConfig.RequiredForOnline = "no";
        };
      };

      networking.firewall.trustedInterfaces = ["br-k3s"];

      # NAT egress for the private cluster subnet (RFC §5.3 option B: kepler is
      # gateway + NAT). Without it, pods/coredns can't reach upstream DNS or pull
      # anything not baked. Masquerade br-k3s -> enp5s0.
      networking.nat = {
        enable = true;
        internalInterfaces = ["br-k3s"];
        externalInterface = "enp5s0";
        # Pods also need discovery's observability stack, which is tailnet-only.
        # Masquerade the cluster subnet onto tailscale0 so Tailscale accepts the
        # egress (source becomes kepler's own TS IP) — push-only, nothing routes
        # back into the pods, so no subnet-route advertisement is needed. iptables
        # backend (no networking.nftables on the fleet).
        extraCommands = ''
          iptables -t nat -A POSTROUTING -s ${subnet}.0/24 -o tailscale0 -j MASQUERADE
        '';
        extraStopCommands = ''
          iptables -t nat -D POSTROUTING -s ${subnet}.0/24 -o tailscale0 -j MASQUERADE 2>/dev/null || true
        '';
      };

      # --- kepler L4 load-balancer (RFC §5.3 / §10b): the one host that's
      # mandatory anyway fronts the cluster. nginx stream (TCP passthrough) — no
      # in-cluster kube-vip/MetalLB. Publishes two LAN IPs + a private registration
      # address. Headless CP apiservers are the backend.
      networking.interfaces.enp5s0.ipv4.addresses = [
        {
          address = apiVip;
          prefixLength = 24;
        }
        {
          address = ingressVip;
          prefixLength = 24;
        }
      ];
      networking.firewall.allowedTCPPorts = [6443 443 1514 1515];

      services.nginx = {
        enable = true;
        # TCP passthrough; apiserver does its own mTLS so we must NOT terminate.
        streamConfig = import ./_k3s-stream.nix {
          inherit lib ingressVip;
          controlPlanes = map addressOf cpNames;
          workers = map addressOf workerNames;
        };
      };

      sops.secrets =
        laneSecretAttrs
        // {
          openbao-harbor-reader-kepler-role-id = {
            inherit sopsFile;
            key = "openbao_harbor_reader_kepler_role_id";
            mode = "0400";
            restartUnits = ["harbor-reader.service"];
          };
          openbao-harbor-reader-kepler-secret-id = {
            inherit sopsFile;
            key = "openbao_harbor_reader_kepler_secret_id";
            mode = "0400";
            restartUnits = ["harbor-reader.service"];
          };
          k3s-bootstrap-argocd-repo-ssh-key = {
            inherit sopsFile;
            key = "k3s_bootstrap/argocd_repo_ssh_key";
            mode = "0400";
          };
          k3s-bootstrap-vault-approle-secret-id = {
            inherit sopsFile;
            key = "k3s_bootstrap/vault_approle_secret_id";
            mode = "0400";
          };
        };

      systemd.tmpfiles.rules = ["d ${bootstrapDir} 0700 root root -"];
      systemd.targets.microvms.wants = ["k3s-bootstrap-materialize.service"];
      microvm.stateDir = "/fast/microvms";
      microvm.autostart = allNames;
      microvm.vms = lib.genAttrs allNames (name: {
        config = mkGuest name;
        # Schedule API downtime explicitly when replacing the server runner.
        restartIfChanged = false;
      });

      systemd.timers.kepler-storage = {
        wantedBy = ["timers.target"];
        timerConfig = {
          OnBootSec = "2min";
          OnUnitActiveSec = "5min";
        };
      };
      systemd.services =
        {
          wazuh-syslog = {
            description = "Forward UniFi syslog to the ready Wazuh worker";
            wantedBy = ["multi-user.target"];
            wants = ["network-online.target"];
            after = ["network-online.target"];
            serviceConfig = {
              ExecStart = "${pkgs.python3}/bin/python3 ${./_wazuh-syslog.py} ${ingressVip} ${hostIp} ${lib.concatMapStringsSep " " addressOf workerNames}";
              DynamicUser = true;
              Restart = "on-failure";
              RestartSec = "5s";
            };
          };
          kepler-storage = {
            description = "Export Kepler snapshot placement and SSD wear";
            path = [pkgs.smartmontools];
            serviceConfig = {
              Type = "oneshot";
              ExecStart = "${storage} collect ${lib.concatStringsSep " " cpNames}";
              TimeoutStartSec = "90s";
            };
          };
          # Pool-import restarts propagate through mounts to every guest.
          zfs-import-fast-pool.restartIfChanged = false;
          zfs-import-bulk-pool.restartIfChanged = false;
          harbor-reader = {
            # Stopping a required bootstrap service also stops running guests.
            restartIfChanged = false;
            requiredBy = map (name: "microvm@${name}.service") allNames;
            before = map (name: "microvm@${name}.service") allNames;
            # Retry dependency-failed guests when the reader itself restarts.
            wants = map (name: "microvm@${name}.service") allNames;
          };
          k3s-bootstrap-materialize = {
            restartIfChanged = false;
            description = "Materialize k3s bootstrap credentials for cp-1";
            requiredBy = ["microvm@cp-1.service"];
            before = ["microvm@cp-1.service"];
            serviceConfig = {
              Type = "oneshot";
              RemainAfterExit = true;
              UMask = "0077";
            };
            script = ''
              for _ in $(seq 60); do
                if test -s ${config.sops.secrets.k3s-bootstrap-argocd-repo-ssh-key.path} \
                  && test -s ${config.sops.secrets.k3s-bootstrap-vault-approle-secret-id.path}${laneSecretsReady}; then
                  break
                fi
                sleep 5
              done
              test -s ${config.sops.secrets.k3s-bootstrap-argocd-repo-ssh-key.path}
              test -s ${config.sops.secrets.k3s-bootstrap-vault-approle-secret-id.path}
              install -m 0400 ${config.sops.secrets.k3s-bootstrap-argocd-repo-ssh-key.path} \
                ${bootstrapDir}/argocd_repo_ssh_key
              install -m 0400 ${config.sops.secrets.k3s-bootstrap-vault-approle-secret-id.path} \
                ${bootstrapDir}/vault_approle_secret_id
              ${laneMaterialize}
            '';
          };

          k3s-cluster-token = {
            restartIfChanged = false;
            description = "Provision the k3s join token";
            wantedBy = ["multi-user.target"];
            before = map (n: "microvm@${n}.service") allNames;
            serviceConfig = {
              Type = "oneshot";
              RemainAfterExit = true;
            };
            script = ''
              mkdir -p ${tokenDir}
              if [ ! -s ${tokenDir}/token ]; then
                umask 077
                head -c 32 /dev/urandom | base64 > ${tokenDir}/token
              fi
            '';
          };

          # Do not start guests until their persistent ZFS state is mounted.
          "microvm@" = {
            requires = ["kepler-vm-storage@%i.service"];
            after = ["kepler-vm-storage@%i.service"];
            unitConfig.RequiresMountsFor = "/fast/microvms";
          };
          "microvm-set-booted@" = {
            unitConfig.RequiresMountsFor = "/fast/microvms";
          };
        }
        # virtiofsd captures the underlying directory before the guest starts.
        // lib.genAttrs' cpNames (name:
          lib.nameValuePair "microvm-virtiofsd@${name}" {
            overrideStrategy = "asDropin";
            restartIfChanged = false;
            unitConfig.RequiresMountsFor = ["/bulk"];
            # Pre-start and main processes have separate mount namespaces.
            serviceConfig = {
              PrivateMounts = true;
              RuntimeDirectory = snapshotRuntime name;
              RuntimeDirectoryMode = "0700";
              ExecStart = [
                ""
                "${storage} serve ${name} ${pkgs.util-linux}/bin/mount ${config.microvm.stateDir}/${name}/current/bin/virtiofsd-run"
              ];
            };
          })
        // lib.genAttrs' allNames (name:
          lib.nameValuePair "kepler-vm-storage@${name}" {
            description = "Verify the dedicated VM dataset and ${name} image";
            unitConfig.RequiresMountsFor = "/fast/microvms";
            serviceConfig.Type = "oneshot";
            path = [pkgs.util-linux config.boot.zfs.package];
            script = ''
              set -eu
              test "$(findmnt -nro SOURCE -M /fast/microvms)" = fast-pool/kepler-vms16
              test "$(zfs get -Hp -o value recordsize fast-pool/kepler-vms16)" = 16384
              image=/fast/microvms/${name}/root.img
              test ! -L /fast/microvms/${name}
              test -f "$image" && test ! -L "$image" || exit 1
              test "$(stat -c %h "$image")" = 1
              test "$(findmnt -nro SOURCE -T "$image")" = fast-pool/kepler-vms16
              test "$(stat -c %s "$image")" -eq ${toString ((nodeSpec name).disk * 1048576)}
              test "$(blkid -p -s TYPE -o value "$image")" = ext4
            '';
          })
        // lib.genAttrs' allNames (name:
          lib.nameValuePair "install-microvm-${name}" {
            requires = ["kepler-vm-storage@${name}.service"];
            after = ["kepler-vm-storage@${name}.service"];
            unitConfig.RequiresMountsFor = "/fast/microvms";
          })
        # Order worker startup after the server VM.
        // lib.genAttrs' cpNames (name:
          lib.nameValuePair "microvm@${name}" {
            overrideStrategy = "asDropin";
            serviceConfig.CPUWeight = 200;
            after = lib.optional (name == "cp-1") "k3s-bootstrap-materialize.service";
            requires = lib.optional (name == "cp-1") "k3s-bootstrap-materialize.service";
          })
        // lib.mapAttrs' (name: pred:
          lib.nameValuePair "microvm@${name}" {
            overrideStrategy = "asDropin";
            serviceConfig.CPUWeight = 100;
            after = ["microvm@${pred}.service"];
          }) (lib.genAttrs workerNames (_: "cp-1"));
    };
  };
}
