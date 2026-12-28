"""Qwen4 owns the GPUs at boot. DeepSeek stays available for rollback."""
import hashlib
import re
import subprocess
from pathlib import Path

APOLLO = Path(__file__).resolve().parents[2] / "modules/hosts/apollo"


def test_qwen4_is_local_and_mutually_exclusive():
    host = (APOLLO / "default.nix").read_text()
    assert "m.nixos.apollo-qwen4" in host
    rollback = host.split("systemd.services.apollo-ai = {")[1].split("serviceConfig =")[0]
    assert "wantedBy" not in rollback
    unit = (APOLLO / "qwen4.nix").read_text()
    assert 'wantedBy = ["multi-user.target"]' in unit
    assert 'conflicts = ["apollo-ai.service"]' in unit
    assert 'after = ["apollo-ai.service" "nvidia-conservative-clocks.service"]' in unit
    assert 'host = "127.0.0.1"' in unit
    assert 'BASALT_QWEN4_CHAT_INSTRUCTION = "Default to short' in unit
    assert "max-context = 262144;" in unit
    assert "max-running = 2;" in unit
    assert 'kv-pool = "full";' in unit
    assert "18641" not in (APOLLO / "networking.nix").read_text()
    assert 'User = config.username' in unit
    assert "/mnt/data" not in unit
    assert 'root = "/var/lib/basalt/qwen4-0.11.0-compact"' in unit
    assert 'requires = ["nvidia-conservative-clocks.service"]' in unit
    assert "ExecStartPost = warmup;" in unit


def test_rejects_unpinned_cuda_libraries(tmp_path):
    # Use empty fixture files in place of the three deployment payloads.
    check = (APOLLO / "_qwen4-libs.sh").read_text()
    assert "builtins.readFile ./_qwen4-libs.sh" in (APOLLO / "qwen4.nix").read_text()
    check = re.sub(r"[0-9a-f]{64}", hashlib.sha256(b"").hexdigest(), check)
    for name in ("lib/libcudart.so.13", "lib/libcublas.so.13", "lib/libcublasLt.so.13"):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.touch()

    def verify():
        return subprocess.run(["bash", "-eu", "-c", check], cwd=tmp_path).returncode

    assert verify() == 0
    (tmp_path / "lib/libcuda.so.1").touch()
    assert verify() != 0


def test_engine_uses_staged_expert_profile():
    # With an explicit ELF loader, /proc/self/exe points to glibc.
    unit = (APOLLO / "qwen4.nix").read_text()
    assert 'expert-profile = "${root}/data/profiles/qwen4exp-40x256.prof";' in unit


def test_discovery_can_only_call_chat_and_pqnld_on_qwen4():
    unit = (APOLLO / "qwen4.nix").read_text()
    assert "--vllm-url http://127.0.0.1:18641" in unit
    assert "--model qwen4" in unit
    assert "--host 127.0.0.1 --port 18642" in unit
    assert "specific_token_scores = true" in unit
    assert "allow_partial_readout = false" in unit
    assert "addr = config.flake.fleet.hosts.apollo.tailscaleIp" in unit
    assert "allow ${config.flake.fleet.hosts.discovery.tailscaleIp};" in unit
    assert "deny all;" in unit
    for prefix, port in [("", 18641), ("/pqnld", 18642)]:
        assert f'locations."= {prefix}/v1/chat/completions".proxyPass = "http://127.0.0.1:{port}/v1/chat/completions"' in unit
