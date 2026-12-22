# Fetch cp-1's admin kubeconfig → repoint at the LB admin endpoint (via discovery)
# → rename context to 'homelab' → ~/.kube/config. Run after a fresh laptop
# or a cluster reform. cp-1 (clusterInit server, 10.250.0.11) is on the private
# subnet, reached by agent-forward (kepler sshd disallows TCP forwarding).
kubeconfig:
    #!/usr/bin/env bash
    set -euo pipefail
    mkdir -p ~/.kube
    tmp=$(mktemp ~/.kube/config.XXXXXX)
    trap 'rm -f "$tmp"' EXIT
    ssh -A -o StrictHostKeyChecking=accept-new -p 2222 erik@{{ip_kepler}} \
        'ssh -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/dev/null root@10.250.0.11 "cat /etc/rancher/k3s/k3s.yaml"' \
        | sed 's#https://127.0.0.1:6443#https://k8s.pastelariadev.com:6443#' \
        | sed 's/: default$/: homelab/' \
        > "$tmp"
    chmod 600 "$tmp"
    mv "$tmp" ~/.kube/config
    trap - EXIT
    echo ":: kubeconfig → context $(kubectl config current-context)"
    kubectl get nodes

# LAN-direct kubeconfig → apiserver VIP 192.168.10.245 (cert SAN covers it),
# bypassing discovery's stream-proxy. Use on the kepler LAN or when discovery is
# down (grill §5 — admin access must not depend on a second host). Separate file;
# use via `KUBECONFIG=~/.kube/homelab-lan.yaml kubectl …`.
kubeconfig-lan:
    #!/usr/bin/env bash
    set -euo pipefail
    mkdir -p ~/.kube
    tmp=$(mktemp ~/.kube/homelab-lan.yaml.XXXXXX)
    trap 'rm -f "$tmp"' EXIT
    ssh -A -o StrictHostKeyChecking=accept-new -p 2222 erik@{{ip_kepler}} \
        'ssh -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/dev/null root@10.250.0.11 "cat /etc/rancher/k3s/k3s.yaml"' \
        | sed 's#https://127.0.0.1:6443#https://192.168.10.245:6443#' \
        | sed 's/: default$/: homelab-lan/' \
        > "$tmp"
    chmod 600 "$tmp"
    mv "$tmp" ~/.kube/homelab-lan.yaml
    trap - EXIT
    echo ":: LAN kubeconfig → ~/.kube/homelab-lan.yaml (context homelab-lan)"
    KUBECONFIG=~/.kube/homelab-lan.yaml kubectl get nodes

# Restart a managed Compose stack after pulling, e.g. just kick-stack kepler monitoring
kick-stack target stack:
    #!/usr/bin/env bash
    set -euo pipefail
    IP="$(just _host-ip {{target}})"
    # restart (not start): the unit is RemainAfterExit, so `start` no-ops once
    # active and would not re-run `compose up -d --remove-orphans`.
    ssh -p 2222 erik@$IP 'uid=$(id -u); sudo systemctl start user-runtime-dir@$uid.service user@$uid.service; export XDG_RUNTIME_DIR=/run/user/$uid; systemctl --user restart podman-compose-{{stack}}.service'
    ssh -p 2222 erik@$IP 'export XDG_RUNTIME_DIR=/run/user/$(id -u); systemctl --user status podman-compose-{{stack}}.service --no-pager -n10'

# Recover the existing canary without changing credentials or reinstalling it.
recover-wazuh-agent-canary:
    ssh -p 2222 -o BatchMode=yes erik@{{ip_orion}} 'sudo -n systemctl start wazuh-agent-vault.service syslog.service podman-wazuh-agent.service'
    just probe-wazuh-agent-canary

# Live proof for Orion's Kubernetes-backed Wazuh canary.
verify-wazuh-agent-canary:
    #!/usr/bin/env bash
    set -euo pipefail
    ssh -p 2222 erik@{{ip_orion}} 'set -euo pipefail
      systemctl is-active wazuh-agent-vault.service podman-wazuh-agent.service syslog.service
      sudo podman inspect wazuh-agent | jq -e '\''.[0].State.Status == "running"'\'' >/dev/null'
    echo ":: Manager enrollment"
    kubectl --context homelab -n wazuh exec statefulset/wazuh-manager-master -c wazuh-manager -- \
      sh -c '/var/ossec/bin/agent_control -lc | grep -F orion-canary >/dev/null'
    echo ":: Attributed host SSH alert"
    kubectl --context homelab -n wazuh exec statefulset/wazuh-manager-worker -c wazuh-manager -- \
      tail -n 10000 /var/ossec/logs/alerts/alerts.json | \
      jq -R -e 'fromjson? | select(.agent.name == "orion-canary" and .location == "/var/log/wazuh-host/sshd.log" and ((.rule.groups // []) | index("sshd"))) | true' >/dev/null
    echo ":: Orion Wazuh canary enrolled and host SSH alerts present"

probe-wazuh-agent-canary:
    #!/usr/bin/env bash
    set -euo pipefail
    marker="wazuh-$(cat /proc/sys/kernel/random/uuid)"
    ssh -p 2222 -o BatchMode=yes erik@{{ip_orion}} "bash -s -- $marker" <<'REMOTE'
    set -euo pipefail
    marker=$1
    ! getent passwd "$marker" >/dev/null
    known_hosts=$(mktemp)
    trap 'rm -f -- "$known_hosts"' EXIT
    awk '{print "[127.0.0.1]:2222 " $1 " " $2}' /etc/ssh/ssh_host_ed25519_key.pub >"$known_hosts"
    since=$(date --iso-8601=seconds)
    excluded="wazuh-excluded-$(cat /proc/sys/kernel/random/uuid)"
    sudo systemd-run --quiet --wait --collect --unit="$excluded" \
      --property=SyslogIdentifier=sshd-session --property=StandardOutput=journal \
      /run/current-system/sw/bin/printf '%s\n' \
      "Failed password for invalid user $excluded from 192.0.2.1 port 4242 ssh2"
    sudo journalctl --sync
    sudo journalctl -u "$excluded.service" --since "$since" --no-pager -o cat | grep -F "$excluded" >/dev/null
    status=0
    ssh -F /dev/null -p 2222 -o BatchMode=yes -o ConnectTimeout=5 \
      -o ConnectionAttempts=1 -o PreferredAuthentications=none \
      -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$known_hosts" \
      -o GlobalKnownHostsFile=/dev/null -o HostKeyAlgorithms=ssh-ed25519 \
      "$marker@127.0.0.1" true >/dev/null 2>&1 || status=$?
    test "$status" -eq 255
    sudo journalctl --sync
    sudo journalctl -u sshd.service --since "$since" --no-pager -o cat | grep -F "$marker" >/dev/null
    seen=false
    for _ in {1..30}; do
      status=0
      sudo grep -F "$marker" /var/log/wazuh-host/sshd.log >/dev/null || status=$?
      if [ "$status" -eq 0 ]; then seen=true; break; fi
      test "$status" -eq 1
      sleep 2
    done
    "$seen"
    status=0
    sudo grep -F "$excluded" /var/log/wazuh-host/sshd.log >/dev/null || status=$?
    test "$status" -eq 1
    REMOTE
    seen=false
    for _ in {1..30}; do
      if kubectl --context homelab -n wazuh exec statefulset/wazuh-manager-worker -c wazuh-manager -- \
        tail -n 10000 /var/ossec/logs/alerts/alerts.json | \
        jq -R -e --arg marker "$marker" 'fromjson? | select(.agent.name == "orion-canary" and .location == "/var/log/wazuh-host/sshd.log" and ((.rule.groups // []) | index("sshd")) and ((.full_log // "") | contains($marker))) | true' >/dev/null; then
        seen=true
        break
      fi
      sleep 2
    done
    "$seen"
    just verify-wazuh-agent-canary

stop-k3s-worker target:
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{target}}" in
      w-1|w-2|w-3) ;;
      *) echo "invalid worker: {{target}}" >&2; exit 2 ;;
    esac
    uncordon_on_failure() {
      exit_code=$?
      trap - EXIT
      if (( exit_code != 0 )); then
        kubectl --context homelab uncordon "{{target}}" >/dev/null 2>&1 || true
      fi
      exit "$exit_code"
    }
    trap uncordon_on_failure EXIT
    kubectl --context homelab drain "{{target}}" \
      --ignore-daemonsets --delete-emptydir-data --timeout=5m
    ssh -p 2222 erik@{{ip_kepler}} 'sudo systemctl stop microvm@{{target}}.service
      state=$(sudo systemctl is-active microvm@{{target}}.service || true)
      test "$state" = inactive'
    trap - EXIT

restart-k3s-worker target:
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{target}}" in
      w-1|w-2|w-3) ;;
      *) echo "invalid worker: {{target}}" >&2; exit 2 ;;
    esac
    ssh -p 2222 erik@{{ip_kepler}} "sudo systemctl restart microvm@{{target}}.service"
    kubectl --context homelab wait --for=condition=Ready node/{{target}} --timeout=5m
    kubectl --context homelab uncordon {{target}}

# Read-only proof for the k3s guest reconciler and embedded-etcd metrics.
verify-k3s-observability:
    #!/usr/bin/env bash
    set -euo pipefail
    ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -p 2222 erik@{{ip_kepler}} '
      set -euo pipefail
      for attempt in $(seq 1 60); do
        states=$(sudo systemctl is-active microvm@cp-1.service microvm@cp-2.service microvm@cp-3.service || true)
        if [ "$(printf "%s\n" "$states" | grep -c "^active$")" -eq 3 ]; then
          break
        fi
        if [ "$attempt" -eq 60 ]; then
          printf "%s\n" "$states" >&2
          exit 1
        fi
        sleep 5
      done
      for node in 11 12 13; do
        echo "Checking cp-${node#1}"
        ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=5 root@10.250.0.$node \
          "systemctl is-active k3s.service && systemctl is-active k3s-manifest-reconcile.service"
        curl --fail --silent --show-error --max-time 5 http://10.250.0.$node:2381/metrics \
          | grep -c "^etcd_server_has_leader 1$" | grep -qx 1
      done
    '
    contexts=$(kubectl config get-contexts -o name)
    context=homelab
    if ! grep -Fxq homelab <<<"$contexts" && [[ -r "$HOME/.kube/homelab-lan.yaml" ]]; then
      export KUBECONFIG="$HOME/.kube/homelab-lan.yaml"
      context=homelab-lan
    fi
    # Prometheus images need no shell or HTTP client. Use a private local port.
    log=$(mktemp)
    kubectl --context "$context" -n monitoring port-forward --address 127.0.0.1 \
      statefulset/prometheus-monitoring-kube-prometheus-prometheus :9090 >"$log" 2>&1 &
    pid=$!
    trap 'kill "$pid" 2>/dev/null || true; wait "$pid" || true; rm -f "$log"' EXIT
    for _ in {1..100}; do
      port=$(sed -n 's/^Forwarding from 127\.0\.0\.1:\([0-9]*\) -> 9090$/\1/p' "$log")
      if [[ -n "$port" ]] || ! kill -0 "$pid" 2>/dev/null; then break; fi
      sleep 0.1
    done
    if [[ -z "$port" ]]; then cat "$log" >&2; exit 1; fi
    curl -fsS --max-time 10 --get --data-urlencode 'query=up{job="etcd"}' \
      "http://127.0.0.1:$port/api/v1/query" |
      jq -e '[.data.result[] | select(.value[1] == "1") | .metric.instance] | sort == ["cp-1","cp-2","cp-3"]'

# Grow existing k3s root images to the sizes declared in k3s-cluster.nix.
# Offline + grow-only: shrinking or an unexpected filesystem aborts.
resize-kepler-k3s-disks:
    #!/usr/bin/env bash
    set -euo pipefail
    ssh -p 2222 erik@{{ip_kepler}} 'sudo bash -s' <<'REMOTE'
      set -euo pipefail
      declare -A sizes=(
        [cp-1]=32768 [cp-2]=32768 [cp-3]=32768
        [w-1]=131072 [w-2]=131072
      )
      names=(cp-1 cp-2 cp-3 w-1 w-2)
      systemctl stop microvms.target "${names[@]/#/microvm@}"
      trap 'systemctl start microvms.target' EXIT
      for name in "${names[@]}"; do
        image="/fast/microvms/$name/root.img"
        test -f "$image"
        file -s "$image" | grep -q 'ext4 filesystem'
        current=$(stat -c %s "$image")
        wanted=$((sizes[$name] * 1024 * 1024))
        (( current > wanted )) && {
          echo "refusing to shrink $name: $current > $wanted" >&2
          exit 1
        }
        if (( current < wanted )); then
          truncate -s "$wanted" "$image"
        fi
        e2fsck -fp "$image" || [ "$?" -eq 1 ]
        resize2fs "$image"
      done
      trap - EXIT
      systemctl start microvms.target
    REMOTE

# Read-only proof that cp-1's timer last reconciled both bootstrap Secrets.
verify-k3s-bootstrap:
    #!/usr/bin/env bash
    set -euo pipefail
    ssh -p 2222 erik@{{ip_kepler}} '
      set -euo pipefail
      ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/dev/null root@10.250.0.11 '\''
        set -euo pipefail
        systemctl is-active k3s-bootstrap-secrets.timer
        test "$(systemctl show k3s-bootstrap-secrets.service -p Result --value)" = success
        k3s kubectl -n argocd get secret homelab-gitops-repo -o name
        k3s kubectl -n external-secrets get secret vault-approle -o name
        k3s kubectl wait --for=condition=Ready clustersecretstore/vault-discovery --timeout=2m
      '\''
    '

# Read-only startup detail for k3s microVMs and their virtiofs helpers.
diagnose-k3s-guests:
    ssh -p 2222 erik@{{ip_kepler}} "sudo systemctl list-jobs --no-pager; sudo systemctl status microvms.target k3s-bootstrap-materialize.service microvm@cp-{1,2,3}.service --no-pager -l; sudo journalctl -b -u k3s-bootstrap-materialize.service -u microvm@cp-1.service -u install-microvm-cp-1.service --no-pager -n 120; sudo find -L /run/secrets -maxdepth 2 -printf 'secret-path %P %y\n'; sudo find /run/k3s-bootstrap -maxdepth 1 -type f -printf 'host %f %s bytes\n'; ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/dev/null root@10.250.0.11 'find /run/k3s-bootstrap -maxdepth 1 -type f -printf \"guest %f %s bytes\\n\"; systemctl status k3s.service k3s-bootstrap-secrets.service k3s-bootstrap-secrets.timer --no-pager -l; journalctl -b -u k3s.service -u k3s-bootstrap-secrets.service --no-pager -n 120'"

# Retry the exact bootstrap dependency chain after a diagnosed boot failure.
recover-k3s-bootstrap-guest:
    ssh -p 2222 erik@{{ip_kepler}} "sudo systemctl reset-failed k3s-bootstrap-materialize.service microvm@cp-1.service; sudo systemctl start k3s-bootstrap-materialize.service microvm@cp-1.service"

# Acceptance test: delete only the two bootstrap Secrets, run the reconciler,
# and prove both return. Values are never read or printed.
test-k3s-bootstrap-recovery:
    #!/usr/bin/env bash
    set -euo pipefail
    ssh -p 2222 erik@{{ip_kepler}} '
      set -euo pipefail
      ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/dev/null root@10.250.0.11 '\''
        set -euo pipefail
        k3s kubectl -n argocd delete secret homelab-gitops-repo
        k3s kubectl -n external-secrets delete secret vault-approle
        systemctl start k3s-bootstrap-secrets.service
        k3s kubectl -n argocd get secret homelab-gitops-repo -o name
        k3s kubectl -n external-secrets get secret vault-approle -o name
        k3s kubectl wait --for=condition=Ready clustersecretstore/vault-discovery --timeout=2m
      '\''
    '

# Rotate ESO's dedicated AppRole secret ID and capture both k3s bootstrap
# credentials directly into sops. Secret values never enter argv or stdout.
capture-k3s-bootstrap-secrets:
    #!/usr/bin/env bash
    set -euo pipefail
    token=$(sops --decrypt --extract '["vault_root_token"]' secrets/sops/secrets.yaml)
    secret_id=$(
      printf '%s\n' "$token" | ssh -p 2222 erik@{{ip_discovery}} '
        set -euo pipefail
        IFS= read -r token
        cfg=$(mktemp)
        trap "rm -f $cfg" EXIT
        printf "X-Vault-Token: %s\n" "$token" > "$cfg"
        unset token
        chmod 600 "$cfg"
        curl --header @"$cfg" --silent --show-error --fail --request POST \
          "http://127.0.0.1:8200/v1/auth/approle/role/eso/secret-id" \
          | jq -er .data.secret_id
      '
    )
    unset token
    printf '%s' "$secret_id" | jq -Rs . \
      | sops set --value-stdin secrets/sops/secrets.yaml '["k3s_bootstrap"]["vault_approle_secret_id"]'
    unset secret_id
    kubectl --context homelab -n argocd get secret homelab-gitops-repo \
      -o jsonpath='{.data.sshPrivateKey}' \
      | base64 --decode \
      | jq -Rs . \
      | sops set --value-stdin secrets/sops/secrets.yaml '["k3s_bootstrap"]["argocd_repo_ssh_key"]'
    echo ":: k3s bootstrap credentials encrypted in sops"

# Mint lane-scoped ESO AppRole credentials after homelab-iac has applied the
# policies/roles. Values travel only through stdin and encrypted Sops writes.
capture-k3s-vault-lane-secrets:
    #!/usr/bin/env bash
    set -euo pipefail
    token=$(sops --decrypt --extract '["vault_root_token"]' secrets/sops/secrets.yaml)
    for lane in platform homelab home-services; do
      credentials=$(
        printf '%s\n%s\n' "$token" "$lane" | ssh -p 2222 erik@{{ip_discovery}} '
          set -euo pipefail
          IFS= read -r token
          IFS= read -r lane
          case "$lane" in platform|homelab|home-services) ;; *) exit 2 ;; esac
          cfg=$(mktemp)
          trap "rm -f $cfg" EXIT
          printf "X-Vault-Token: %s\n" "$token" > "$cfg"
          unset token
          chmod 600 "$cfg"
          role_id=$(curl --header @"$cfg" --silent --show-error --fail \
            "http://127.0.0.1:8200/v1/auth/approle/role/eso-$lane/role-id" | jq -er .data.role_id)
          secret_id=$(curl --header @"$cfg" --silent --show-error --fail --request POST \
            "http://127.0.0.1:8200/v1/auth/approle/role/eso-$lane/secret-id" | jq -er .data.secret_id)
          jq -cn --arg role_id "$role_id" --arg secret_id "$secret_id" "\$ARGS.named"
        '
      )
      lane_key=${lane//-/_}
      role_path='["k3s_bootstrap"]["vault_approle_'"$lane_key"'_role_id"]'
      secret_path='["k3s_bootstrap"]["vault_approle_'"$lane_key"'_secret_id"]'
      jq -er .role_id <<<"$credentials" | jq -Rs . \
        | sops set --value-stdin secrets/sops/secrets.yaml "$role_path"
      jq -er .secret_id <<<"$credentials" | jq -Rs . \
        | sops set --value-stdin secrets/sops/secrets.yaml "$secret_path"
      unset credentials
    done
    unset token
    echo ":: lane AppRole credentials encrypted in sops"

# Prepare only immutable cp-1 artifacts from a published revision; no activation.
cp1-stage-artifacts revision:
    #!/usr/bin/env bash
    set -euo pipefail
    revision={{quote(revision)}}
    [[ "$revision" =~ ^[a-f0-9]{40}$ ]] || exit 2
    builders=$(just _builders kepler)
    outputs=$(nix build --no-link --print-out-paths \
      --builders "$builders" --max-jobs 0 --builders-use-substitutes --impure --expr \
      "let f = builtins.getFlake \"github:ErikBPF/desktop-nixos/$revision\"; e = f.nixosConfigurations.kepler.config.microvm.vms.cp-1.config; c = e.config; in [ c.system.build.toplevel c.microvm.declaredRunner c.nix.package.out e.pkgs.python3.out (e.pkgs.closureInfo { rootPaths = [ c.system.build.toplevel ]; }) ]")
    mapfile -t artifacts <<< "$outputs"
    test "${#artifacts[@]}" -eq 5
    NIX_SSHOPTS='-o BatchMode=yes -o StrictHostKeyChecking=yes -o ControlPath=none' \
      nix copy --to 'ssh://erik@{{ip_kepler}}:2222?remote-program=sudo%20-n%20nix-store' "${artifacts[@]}"
    for artifact in "${artifacts[@]}"; do
      [[ "$artifact" =~ ^/nix/store/[a-z0-9]{32}-[A-Za-z0-9+._-]+$ ]] || exit 2
    done
    ssh -p 2222 -o BatchMode=yes -o StrictHostKeyChecking=yes -o ControlPath=none \
      erik@{{ip_kepler}} "sudo -n bash -s -- '$revision' ${artifacts[*]}" <<'ROOT'
    set -euo pipefail
    revision=$1; shift
    directory=/nix/var/nix/gcroots/cp1-recovery-$revision
    [[ ! -L "$directory" ]]
    if [[ ! -d "$directory" ]]; then mkdir -m 0700 "$directory"; fi
    [[ $(stat -c '%u:%a' "$directory") == 0:700 ]]
    for artifact in "$@"; do
      nix-store --query --requisites "$artifact" | xargs -r nix-store --check-validity
      link=$directory/$(basename "$artifact")
      if [[ -L "$link" ]]; then [[ $(readlink "$link") == "$artifact" ]]; else ln -s "$artifact" "$link"; fi
    done
    ROOT
    printf '%s\n' "${artifacts[@]}"

# Manifest is already reviewed and materialized privately on Kepler; no discovery.
cp1-activate manifest mode="preview":
    #!/usr/bin/env bash
    set -euo pipefail
    manifest={{quote(manifest)}}
    mode={{quote(mode)}}
    [[ "$manifest" =~ ^/tmp/cp1-activation-[A-Za-z0-9._-]+\.json$ ]] || exit 2
    case "$mode" in preview|activate) ;; *) exit 2;; esac
    ssh -p 2222 -o BatchMode=yes -o StrictHostKeyChecking=yes -o ControlPath=none \
      erik@{{ip_kepler}} "bash -s -- '$manifest' '$mode'" < scripts/activate-cp1.sh

# Read-only source metadata for a reviewed published cp-1 revision.
cp1-artifact-metadata revision:
    #!/usr/bin/env bash
    set -euo pipefail
    revision={{quote(revision)}}
    [[ "$revision" =~ ^[a-f0-9]{40}$ ]] || exit 2
    nix eval --json --impure --expr \
      "let f = builtins.getFlake \"github:ErikBPF/desktop-nixos/$revision\"; e = f.nixosConfigurations.kepler.config.microvm.vms.cp-1.config; c = e.config; in {
        sourceRevision = \"$revision\";
        stateDir = f.nixosConfigurations.kepler.config.microvm.stateDir;
        toplevel = c.system.build.toplevel.outPath;
        runner = c.microvm.declaredRunner.outPath;
        nix = c.nix.package.outPath;
        python = e.pkgs.python3.outPath;
        conditionSystemd = e.pkgs.systemd.outPath;
        registration = toString (e.pkgs.closureInfo { rootPaths = [ c.system.build.toplevel ]; }) + \"/registration\";
        hardware = {
          kernel = toString c.system.build.kernel + \"/\" + c.system.boot.loader.kernelFile;
          initrd = toString c.system.build.initialRamdisk + \"/\" + c.system.boot.loader.initrdFile;
          interfaces = map (i: { inherit (i) type id mac; }) c.microvm.interfaces;
          inherit (c.microvm) volumes shares;
        };
        inherit (c.services.k3s) clusterInit serverAddr;
        wantedBy = c.systemd.services.k3s.wantedBy;
        restart = c.systemd.services.k3s.serviceConfig.Restart;
        timeoutStartSec = if c.systemd.services.k3s.serviceConfig.TimeoutStartSec == \"5min\" then 300 else c.systemd.services.k3s.serviceConfig.TimeoutStartSec;
        bootstrapTimer = c.systemd.timers.k3s-bootstrap-secrets.enable;
        bootstrapService = c.systemd.services.k3s-bootstrap-secrets.enable;
      }"

# Disposable translated systemd ordering only; never accesses a live guest.
test-cp1-durable-boot:
    #!/usr/bin/env bash
    set -euo pipefail
    fixture=$(mktemp)
    trap 'rm -f "$fixture"' EXIT
    nix eval --impure --json --expr 'import ./tests/cp1-durable-boot-order/fixture.nix { baselineUrl = "github:ErikBPF/desktop-nixos/030d17cf4f9d56a40a3205d4af2ae7867a208e7d"; recoveryUrl = "github:ErikBPF/desktop-nixos/228bc67bf427fa1c4d33508f3f5967e2b1008d7a"; }' > "$fixture"
    python3 tests/cp1-durable-boot-order/systemd-smoke.py "$fixture"

# Operator-only private source installation. No service start, credential write or switch.
install-wazuh-backup-transport:
    #!/usr/bin/env bash
    set -euo pipefail
    revision=$(nix eval --raw .#nixosConfigurations.kepler.config.services.wazuhManagerCapture.transportRevision)
    digest=$(nix eval --raw .#nixosConfigurations.kepler.config.services.wazuhManagerCapture.transportSha256)
    python3 scripts/install-wazuh-transport.py --revision "$revision" --sha256 "$digest"
