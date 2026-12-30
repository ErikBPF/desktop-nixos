"""Discovery wiring complements the network-isolated native Conduit test."""
from pathlib import Path

HOST = Path(__file__).resolve().parents[2] / "modules/hosts/discovery"


def test_private_publisher_directory():
    primary = (HOST / "hermes-oci.nix").read_text()
    vault = (HOST / "_vault-agent.nix").read_text()
    assert 'plugins.enabled = ["rtk-rewrite" "conduit"];' in primary
    assert '/opt/data/plugins/conduit:ro"' in primary
    assert 'd /run/romozinha-ntfy 0710 root hermes -' in primary
    assert '"/run/romozinha-ntfy:/run/credentials/romozinha-ntfy:ro"' in primary
    assert "stat -c %a:%u:%g /run/romozinha-ntfy" in primary
    assert "romozinha-ntfy" not in (HOST / "hermes-agents.nix").read_text()
    template = next(t for t in vault.split("template {") if "secret/data/home/romozinha-ntfy" in t)
    assert "NTFY_PUBLISHER_PASSWORD" in template
    assert 'destination = "/run/romozinha-ntfy/password"' in template
    assert 'perms = "0400"' in template and "backup = false" in template
    assert '"hermes:hermes", "/run/romozinha-ntfy/password"' in template


def test_mobile_proxy_accepts_only_push_events_post():
    import re
    import runpy
    config = runpy.run_path(str(HOST / "_romozina.py"))["render"]("T" * 43, "API_SERVER_KEY=" + "A" * 32, "API_SERVER_KEY=" + "M" * 32)
    rules = re.findall(r"~(\^\S+) 1;", config)
    endpoint = "/api/platforms/conduit/events"
    assert any(re.fullmatch(rule, "POST:" + endpoint) for rule in rules)
    for other in ("GET:" + endpoint, "POST:" + endpoint + "?test", "POST:/api/plugins/conduit/v1/events"):
        assert not any(re.fullmatch(rule, other) for rule in rules)
