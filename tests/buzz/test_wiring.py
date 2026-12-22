import re
from pathlib import Path


ROOT = Path(__file__).parents[2]


def test_buzz_is_enabled_for_desktops():
    module_path = ROOT / "modules/dev/buzz.nix"
    assert module_path.exists()

    flake = (ROOT / "flake.nix").read_text()
    profile = (ROOT / "modules/profiles/desktop.nix").read_text()
    module = module_path.read_text()

    assert "buzz-flake" in flake
    assert "m.home.buzz" in profile
    assert "inputs.buzz-flake.homeManagerModules.withPackage" in module
    assert "programs.buzz.enable = true" in module
    assert 'BUZZ_RELAY_URL = "wss://buzz.homelab.pastelariadev.com";' in module


def test_kepler_closes_retired_buzz_port():
    networking = (ROOT / "modules/hosts/kepler/networking.nix").read_text()

    match = re.search(
        r"firewall\.interfaces\.tailscale0\.allowedTCPPorts = \[([^\]]*)\];",
        networking,
    )
    assert match is not None
    ports = set(match.group(1).split())
    assert {"9187", "8085", "8087"} <= ports
    assert "interfaces.wt0" not in networking
    assert "3000" not in ports


def test_kepler_does_not_start_retired_buzz_stack():
    compose = (ROOT / "modules/hosts/kepler/compose.nix").read_text()
    assert '"buzz"' not in compose
    assert '"infra"' in compose and '"sync"' in compose


def test_kepler_verification_excludes_only_the_retired_stack():
    rollout = (ROOT / "just/servarr.just").read_text()
    recovery = (ROOT / "just/kepler.just").read_text()
    assert "buzz" not in rollout
    assert "podman-compose-buzz.service" not in recovery
    for stack in ("infra", "monitoring", "security", "sync"):
        assert stack in rollout.split("kepler) stacks=(", 1)[1].split(")", 1)[0].split()
        assert f"podman-compose-{stack}.service" in recovery


def test_kepler_retires_buzz_scrape_but_keeps_postgres():
    host = (ROOT / "modules/hosts/kepler/default.nix").read_text()
    monitoring = (ROOT / "modules/hosts/kepler/monitoring.nix").read_text()

    assert "m.nixos.kepler-monitoring" in host
    assert 'prometheus.scrape "buzz_relay"' not in monitoring
    assert "127.0.0.1:9102" not in monitoring
    assert "buzz-relay" not in monitoring
    assert 'prometheus.scrape "postgres_kepler"' in monitoring
    assert '"__address__" = "100.90.113.117:9187"' in monitoring
    assert '"job"         = "postgres-kepler"' in monitoring
    assert '"host"        = "kepler"' in monitoring


def test_buzz_owner_key_uses_openbao_runtime_projection():
    agent = (ROOT / "modules/hosts/discovery/_vault-agent.nix").read_text()
    recipes = ("\n".join(p.read_text() for p in [ROOT / "justfile", *sorted((ROOT / "just").glob("*.just"))]))

    assert 'secret/data/home/buzz' in agent
    assert 'destination = "/run/vault-agent/buzz-owner.key"' in agent
    assert "seed-buzz-vault" not in recipes
    assert "BUZZ_OWNER_PRIVATE_KEY" not in recipes
