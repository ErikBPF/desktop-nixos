import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).parents[2]
MODULE = ROOT / "modules/services/harbor-reader.nix"
DISCOVERY = ROOT / "modules/hosts/discovery/default.nix"
ENDEAVOUR = ROOT / "modules/hosts/endeavour/default.nix"
USER = ROOT / "modules/user.nix"
K3S = ROOT / "modules/hosts/kepler/k3s-cluster.nix"
DISCOVERY_VAULT = ROOT / "modules/hosts/discovery/vault.nix"
JUSTFILE = ("\n".join(p.read_text() for p in [ROOT / "justfile", *sorted((ROOT / "just").glob("*.just"))]))


def test_reader_credentials_are_runtime_only_and_host_scoped():
    module = MODULE.read_text()

    assert 'secret/data/fleet/harbor/readers/${cfg.secretName}' in module
    assert 'roleIdFile = lib.mkOption' in module
    assert 'secretIdFile = lib.mkOption' in module
    assert 'RuntimeDirectory = "harbor-reader"' in module
    assert 'RuntimeDirectoryPreserve = "restart"' in module
    assert 'after = ["network-online.target" "sops-nix.service" "tailscaled-autoconnect.service"]' in module
    assert 'wants = ["network-online.target" "tailscaled-autoconnect.service"]' in module
    assert 'perms = "0400"' in module
    assert "ExecStartPost" in module
    assert "for _ in {1..${toString startupWait}}" in module
    assert "[[ -s ${destination} ]]" in module
    assert 'ephemeral = true' not in module
    assert 'environment.etc' not in module


def test_reader_scope_and_startup_window_by_host():
    expression = """hosts: builtins.map (name: let
      c = hosts.${name}.config;
    in {
      inherit (c.services.harborReader) enable secretName format;
      bindings = if name == "challenger" then builtins.map (path:
        (builtins.map (s: s.key) (builtins.filter (s: s.path == path) (builtins.attrValues c.sops.secrets)))
      ) [c.services.harborReader.roleIdFile c.services.harborReader.secretIdFile] else [];
      post = c.systemd.services.harbor-reader.serviceConfig.ExecStartPost;
    }) ["discovery" "endeavour" "challenger" "kepler"]"""
    readers = json.loads(subprocess.check_output(
        ["nix", "eval", "--json", ".#nixosConfigurations", "--apply", expression],
        cwd=ROOT, text=True,
    ))
    for reader, name in zip(readers, ("discovery", "endeavour", "challenger", "kepler"), strict=True):
        assert reader["enable"] and reader["secretName"] == name
        assert reader["format"] == ("k3s" if name == "kepler" else "docker")
        if name == "challenger":
            assert reader["bindings"] == [
                ["openbao_harbor_reader_challenger_role_id"],
                ["openbao_harbor_reader_challenger_secret_id"],
            ]
        wait = 60 if name == "kepler" else 10
        assert f"for _ in {{1..{wait}}}" in reader["post"]


def test_k3s_consumes_runtime_registry_auth_not_store_text():
    source = K3S.read_text()

    assert 'source = "/run/harbor-reader"' in source
    assert 'mountPoint = "/run/harbor-reader"' in source
    assert '"--private-registry=/run/harbor-reader/registries.yaml"' in source
    assert 'environment.etc."rancher/k3s/registries.yaml".text' not in source
    assert 'harbor-reader = {' in source


def test_k3s_alloy_images_are_digest_pinned_through_harbor():
    source = K3S.read_text()

    assert source.count('registry = "harbor.homelab.${domain}";') >= 2
    assert 'repository = "dockerhub/grafana/alloy";' in source
    assert 'digest = "sha256:0f4434c92b3e6cdac38bb129b344e1790c246f7b6e2eaffcc16a5fa363240e33";' in source
    assert 'repository = "quay/prometheus-operator/prometheus-config-reloader";' in source
    assert 'digest = "sha256:7d9e4eea5f1139e602508871f422b0116c60e87c662f3dcd234d5ab60cd0d8c1";' in source


def test_docker_auth_is_owned_by_the_runtime_principal():
    module = MODULE.read_text()
    discovery = DISCOVERY.read_text()
    discovery_vault = DISCOVERY_VAULT.read_text()
    endeavour = ENDEAVOUR.read_text()
    user = USER.read_text()

    assert 'user = lib.mkOption' in module
    assert 'authPath = lib.mkOption' in module
    assert 'User = cfg.user' in module
    assert '"L+ ${cfg.authPath}' in module
    assert '/root/.docker/config.json' not in module

    assert 'user = flakeConfig.username;' in discovery
    assert 'authPath = "/home/${flakeConfig.username}/.docker/config.json";' in discovery
    assert 'owner = username;' in discovery_vault

    assert 'user = flakeConfig.username;' in endeavour
    assert 'authPath = "%t/containers/auth.json";' in endeavour
    assert endeavour.count('owner = flakeConfig.username;') >= 2
    assert "uid = 1000;" in user


def test_fleet_reader_approles_rotate_directly_into_sops():
    recipe = JUSTFILE.split(
        "capture-harbor-fleet-reader-approle-secrets:", 1
    )[1].split("\n# ", 1)[0]

    assert "svc-homelab-iac-openbao-harbor-fleet-readers-publisher" in recipe
    assert "discovery endeavour kepler" in recipe
    assert "svc-desktop-nixos-$identity-harbor-reader" in recipe
    assert "secret-id-accessor/destroy" not in recipe
    assert 'key_prefix="openbao_harbor_reader_${identity}"' in recipe
    assert '${key_prefix}_role_id' in recipe
    assert '${key_prefix}_secret_id' in recipe
    assert recipe.count("sops set --value-stdin") == 2
    assert 'echo "$credentials"' not in recipe


def test_challenger_enrollment_exists_in_the_encrypted_store():
    lines = (ROOT / "secrets/sops/secrets.yaml").read_text().splitlines()
    for suffix in ("role_id", "secret_id"):
        key = f"openbao_harbor_reader_challenger_{suffix}:"
        matches = [line for line in lines if line.startswith(key)]
        encrypted = (len(matches) == 1 and matches[0].startswith(key + " ENC[AES256_GCM,")
                     and matches[0].endswith(",type:str]"))
        assert encrypted, f"Missing encrypted Challenger {suffix}"


def test_podman_auth_follows_user_runtime(tmp_path):
    import os
    import shutil

    import pytest

    if not shutil.which("systemd-tmpfiles"):
        pytest.skip("systemd-tmpfiles unavailable")
    rules = tmp_path / "reader.conf"
    for host in ("endeavour", "challenger"):
        result = subprocess.check_output([
            "nix", "eval", "--json", f".#nixosConfigurations.{host}.config",
            "--apply", """c: {
              user = c.home-manager.users.erik.systemd.user.tmpfiles.rules;
              system = builtins.filter (s: builtins.match ".*containers/auth.json.*" s != null) c.systemd.tmpfiles.rules;
            }""",
        ], cwd=ROOT)
        config = json.loads(result)
        assert not config["system"]
        entries = [s for s in config["user"] if "%t/containers" in s]
        assert len(entries) == 2
        if rules.exists():
            assert rules.read_text().splitlines() == entries
        rules.write_text("\n".join(entries) + "\n")
    command = ["systemd-tmpfiles", "--user", "--create", str(rules)]
    env = dict(os.environ, XDG_RUNTIME_DIR=str(tmp_path))
    subprocess.run(command, env=env, check=True)
    link = tmp_path / "containers/auth.json"
    assert os.readlink(link) == "/run/harbor-reader/config.json"
    link.unlink()
    link.write_text("existing")
    subprocess.run(command, env=env, check=True)
    assert link.read_text() == "existing"
