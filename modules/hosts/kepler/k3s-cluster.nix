# Stable k3s cluster on kepler — each node a NixOS MicroVM.
# See docs/proposals/2026-06-19-kepler-k3s-microvm-cluster.md.
#
# STAGE 2: full topology — 3 control-plane (HA embedded etcd, NoSchedule-tainted)
# + a scalable worker pool. Nodes join via cp-1 directly for now; the kepler L4 LB
# (.245 admin / .250 ingress) and platform baseline are the next steps.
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
    # Traefik cutover (RFC §14) complete: the LB fronts Traefik's NodePort and
    # ingress-nginx has been removed from autoDeployCharts.
    traefikIngressPort = 30444;
    wazuhAgentNodePort = 31514;
    wazuhRegistrationNodePort = 31515;
    wazuhSyslogNodePort = 30514;

    # LB upstream server lists, generated from the topology.
    cpServers = lib.concatMapStringsSep "\n" (i: "        server ${subnet}.${toString (10 + i)}:6443;") [1 2 3];
    workerServers = lib.concatMapStringsSep "\n" (i: "        server ${subnet}.${toString (20 + i)}:${toString traefikIngressPort};") (lib.range 1 cfg.workerCount);
    wazuhAgentServers = lib.concatMapStringsSep "\n" (i: "        server ${subnet}.${toString (20 + i)}:${toString wazuhAgentNodePort};") (lib.range 1 cfg.workerCount);
    wazuhRegistrationServers = lib.concatMapStringsSep "\n" (i: "        server ${subnet}.${toString (20 + i)}:${toString wazuhRegistrationNodePort};") (lib.range 1 cfg.workerCount);
    wazuhSyslogServers = lib.concatMapStringsSep "\n" (i: "        server ${subnet}.${toString (20 + i)}:${toString wazuhSyslogNodePort};") (lib.range 1 cfg.workerCount);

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

    # etcd snapshots land here (kepler's bulk-pool ZFS, /bulk) via a per-CP
    # virtiofs share — survives guest root.img loss. RFC §13.
    etcdSnapshotBase = "/bulk/k3s-etcd-snapshots";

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
    # 3 control-plane nodes (fixed — etcd quorum). cp-1 bootstraps, cp-2/3 join.
    cpNames = ["cp-1" "cp-2" "cp-3"];
    workerNames = map (n: "w-${toString n}") (lib.range 1 cfg.workerCount);
    allNames = cpNames ++ workerNames;

    cpIndex = name: lib.toInt (lib.removePrefix "cp-" name); # 1..3
    workerIndex = name: lib.toInt (lib.removePrefix "w-" name); # 1..N

    # Per-node spec, derived from the name so scaling = bump workerCount.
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
        # Join via the kepler LB (fronts all 3 apiservers) for HA, not a single CP.
        serverAddr =
          if i == 1
          then null
          else "https://${hostIp}:6443";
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
        # configured 3×3G control planes + 3×10G workers use 39 GiB of kepler's
        # ~94 GiB.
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
            source = "${etcdSnapshotBase}/${name}";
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
      # cp-1 joins as an existing etcd member (clusterInit stays off) but runs
      # the same unit defaults as cp-2/cp-3: enabled at boot, Restart=always.
      # The earlier manual-start override left one node NotReady after every
      # kepler reboot until an operator started k3s by hand.
      services.k3s.clusterInit = lib.mkIf (name == "cp-1") (lib.mkForce false);
      services.k3s.serverAddr = lib.mkIf (name == "cp-1") (lib.mkForce "https://10.250.0.13:6443");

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
        description = "Number of worker (agent) microvm nodes. Scale: bump + switch.";
      };
      workerMem = lib.mkOption {
        type = lib.types.int;
        default = 10240;
        description = "RAM (MiB) per worker. Kepler configures 3×10 GiB workers + 3×3 GiB control planes: 39 GiB of ~94 GiB total. Sized above the measured pod working set (~22 GiB requests, 74% of 30 GiB); note two survivors after a lost worker hold only 20 GiB, so part of an evicted set stays Pending. ARC yields under pressure.";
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
      networking.firewall.allowedUDPPorts = [5514];

      services.nginx = {
        enable = true;
        # TCP passthrough; apiserver does its own mTLS so we must NOT terminate.
        streamConfig = ''
          upstream k3s-apiserver {
          ${cpServers}
          }
          upstream k3s-ingress {
          ${workerServers}
          }
          upstream k3s-wazuh-agent {
          ${wazuhAgentServers}
          }
          upstream k3s-wazuh-registration {
          ${wazuhRegistrationServers}
          }
          upstream k3s-wazuh-syslog {
          ${wazuhSyslogServers}
          }
          # Listen on all interfaces so the endpoints answer on the LAN (.245/.250
          # aliases + private 10.250.0.1 registration) AND kepler's Tailscale IP —
          # discovery's SWAG is on a different physical LAN and reaches kepler only
          # over the tailnet (RFC §5.3 / 4d).
          server { listen 6443; proxy_pass k3s-apiserver; proxy_timeout 600s; }
          server { listen 443; proxy_pass k3s-ingress; proxy_timeout 600s; }
          server { listen ${ingressVip}:1514; proxy_pass k3s-wazuh-agent; proxy_timeout 600s; }
          server { listen ${ingressVip}:1515; proxy_pass k3s-wazuh-registration; proxy_timeout 600s; }
          server { listen ${ingressVip}:5514 udp; proxy_pass k3s-wazuh-syslog; proxy_responses 0; }
        '';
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
        # Activate guest updates one node at a time, preserving etcd quorum.
        restartIfChanged = false;
      });

      systemd.services =
        {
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

          # Provision host-side state before any node starts: the shared join
          # token + the per-CP etcd-snapshot share sources. `before = microvm@*`
          # guarantees the dirs exist before virtiofsd opens them. (tmpfiles can't
          # make these: /bulk is owned by the fleet user and tmpfiles refuses to
          # descend a non-root parent to create root dirs — "unsafe path
          # transition". Plain mkdir as root has no such qualm.) RFC §13.
          k3s-cluster-token = {
            restartIfChanged = false;
            description = "Provision the k3s join token + etcd-snapshot dirs";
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

              for d in ${lib.concatMapStringsSep " " (n: "${etcdSnapshotBase}/${n}") cpNames}; do
                mkdir -p "$d" && chmod 700 "$d"
              done
            '';
          };

          # Do not start guests until their persistent ZFS state is mounted.
          "microvm@" = {
            unitConfig.RequiresMountsFor = "/fast/microvms";
          };
          "microvm-set-booted@" = {
            unitConfig.RequiresMountsFor = "/fast/microvms";
          };
          "microvm@cp-1" = {
            overrideStrategy = "asDropin";
            after = ["k3s-bootstrap-materialize.service"];
            requires = ["k3s-bootstrap-materialize.service"];
          };
        }
        // lib.genAttrs' allNames (name:
          lib.nameValuePair "install-microvm-${name}" {
            unitConfig.RequiresMountsFor = "/fast/microvms";
          })
        # Existing etcd members must start in parallel to form quorum after a
        # reboot. Workers still wait for cp-1's apiserver.
        // lib.mapAttrs' (name: pred:
          lib.nameValuePair "microvm@${name}" {
            overrideStrategy = "asDropin";
            after = ["microvm@${pred}.service"];
          }) (lib.genAttrs workerNames (_: "cp-1"));
    };
  };
}
