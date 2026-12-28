"""Run the observability recipe with disposable cluster clients."""
import os
from pathlib import Path
import subprocess
import textwrap

ROOT = Path(__file__).resolve().parents[2]


def run_probe(tmp_path, context, targets, failed=""):
    recipe = (ROOT / "just/k3s.just").read_text().split(
        "verify-k3s-observability:\n", 1
    )[1].split("\n\n#", 1)[0]
    script = textwrap.dedent(recipe).replace("{{ip_kepler}}", "kepler")
    home = tmp_path / ".kube"
    home.mkdir()
    (home / "homelab-lan.yaml").touch()
    commands = {
        "ssh": """
[[ "$*" == *StrictHostKeyChecking=yes* && "$*" != *UserKnownHostsFile=/dev/null* ]] || exit 1
bash -c "${!#}"
""",
        "sudo": 'exec "$@"',
        "systemctl": 'if [[ "$2" == microvm* ]]; then echo active; else [[ "$2" != "$FAILED" || "$#" -gt 2 ]]; fi',
        "kubectl": """
if [[ "$1" == config ]]; then echo "$PRIMARY"; exit; fi
[[ "$*" == *"port-forward"* && "$*" == *"127.0.0.1"* ]] || exit 1
if [[ "$PRIMARY" == homelab ]]; then
  [[ "$*" == *"--context homelab "* ]] || exit 1
else
  [[ "$*" == *"--context homelab-lan "* && "$KUBECONFIG" == "$HOME/.kube/homelab-lan.yaml" ]] || exit 1
fi
echo 'Forwarding from 127.0.0.1:45678 -> 9090'
exec sleep 10
""",
        "curl": """
if [[ "$*" == *:2381/metrics* ]]; then echo "etcd_server_has_leader 1"; exit; fi
[[ "$*" == *127.0.0.1:45678/* ]] && echo "$RESPONSE"
""",
    }
    for name, body in commands.items():
        path = tmp_path / name
        path.write_text("#!/usr/bin/env bash\n" + body)
        path.chmod(0o700)
    return subprocess.run(
        ["bash", "-c", script], timeout=6,
        env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}",
                 HOME=str(tmp_path), PRIMARY=context, RESPONSE=targets, FAILED=failed)
    )


TARGET = '{"metric":{"instance":"cp-1"},"value":[1,"1"]}'
HEALTHY = '{"data":{"result":[' + TARGET + ']}}'


def test_lan_fallback(tmp_path):
    assert run_probe(tmp_path, "other", HEALTHY).returncode == 0


def test_prefer_homelab(tmp_path):
    assert run_probe(tmp_path, "homelab", HEALTHY).returncode == 0


def test_duplicate_target_fails(tmp_path):
    assert run_probe(tmp_path, "homelab", HEALTHY.replace(TARGET, TARGET + "," + TARGET)).returncode != 0


def test_retired_target_fails(tmp_path):
    assert run_probe(tmp_path, "homelab", HEALTHY.replace("cp-1", "cp-3")).returncode != 0


def test_inactive_k3s_is_not_masked_by_active_reconciler(tmp_path):
    assert run_probe(tmp_path, "homelab", HEALTHY, "k3s.service").returncode != 0
