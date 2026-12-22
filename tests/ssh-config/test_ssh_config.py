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
