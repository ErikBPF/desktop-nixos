"""The optional GPU service must preserve the existing DeepSeek boot path."""
from pathlib import Path

APOLLO = Path(__file__).resolve().parents[2] / "modules/hosts/apollo"


def test_qwen4_is_local_and_mutually_exclusive():
    host = (APOLLO / "default.nix").read_text()
    assert "m.nixos.apollo-qwen4" in host
    assert 'wantedBy = ["multi-user.target"]' in host.split("systemd.services.apollo-ai = {")[1]
    unit = (APOLLO / "qwen4.nix").read_text()
    assert "wantedBy" not in unit
    assert 'conflicts = ["apollo-ai.service"]' in unit
    assert 'after = ["apollo-ai.service" "apollo-ai-storage.service" "nvidia-conservative-clocks.service"]' in unit
    assert 'host = "127.0.0.1"' in unit
    assert "18641" not in (APOLLO / "networking.nix").read_text()
    assert 'User = config.username' in unit
    assert 'RequiresMountsFor = "/mnt/data"' in unit
    assert 'requires = ["apollo-ai-storage.service" "nvidia-conservative-clocks.service"]' in unit
    assert "ExecStartPost = warmup;" in unit
