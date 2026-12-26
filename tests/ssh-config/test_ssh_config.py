from pathlib import Path


SSH_MODULE = Path(__file__).parents[2] / "modules/ssh.nix"


def test_nixos_fleet_hosts_default_to_hardened_ssh_port():
    text = SSH_MODULE.read_text()
    fleet_hosts = {
        "apollo",
        "archinaut",
        "challenger",
        "discovery",
        "endeavour",
        "kepler",
        "orion",
        "pathfinder",
        "telstar",
        "vanguard",
        "voyager",
    }

    host_line = next(
        line.strip()
        for line in text.splitlines()
        if line.strip().startswith("Host ") and "discovery" in line.split()
    )
    assert fleet_hosts <= set(host_line.split()[1:])
    block = text.split(host_line, 1)[1].split("\n\n", 1)[0]
    assert "Port 2222" in block
    assert "User erik" in block


def test_read_only_config_is_replaced_atomically():
    text = SSH_MODULE.read_text()
    assert "mktemp ~/.ssh/config.XXXXXX" in text
    assert 'mv -f "$config_tmp" ~/.ssh/config' in text


def test_work_vm_aliases_jump_through_endeavour_elsewhere():
    text = SSH_MODULE.read_text()

    assert 'onEndeavour = (osConfig.networking.hostName or "") == "endeavour"' in text
    assert "Host ubuntu-work" in text
    assert "HostName 192.168.122.74" in text
    assert "ProxyJump endeavour" in text
    assert "Host ubuntu-work-socks" in text
    assert "DynamicForward 127.0.0.1:1080" in text
    assert "ExitOnForwardFailure yes" in text


def test_kepler_uses_only_ed25519_for_orion(tmp_path):
    import subprocess

    text = subprocess.check_output([
        "nix", "eval", "--raw",
        '.#nixosConfigurations.kepler.config.home-manager.users.erik.home.file.".ssh/ro_config".text',
    ], cwd=SSH_MODULE.parents[1], text=True)
    config = tmp_path / "config"
    config.write_text(text)

    def options(host):
        return subprocess.check_output(
            ["ssh", "-G", "-F", str(config), host], text=True
        ).splitlines()

    for host in ("orion", "192.168.10.220", "100.72.85.73"):
        lines = options(host)
        assert "identitiesonly yes" in lines
        assert [line for line in lines if line.startswith("identityfile ")] == [
            "identityfile ~/.ssh/id_ed25519"
        ]
        assert "port 2222" in lines
    assert "identityfile ~/.ssh/id_rsa" in options("github_nstech")
    assert "identitiesonly no" in options("orion-builder")
    assert "identitiesonly no" in options("nix-ssh@orion")
