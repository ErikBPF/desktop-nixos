import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[2]
K3S = (ROOT / "modules/hosts/kepler/k3s-cluster.nix").read_text()
FIREWALL = (ROOT / "modules/hosts/kepler/networking.nix").read_text()


def test_wazuh_node_kernel_setting_is_host_owned():
    assert 'boot.kernel.sysctl."vm.max_map_count" = 262144;' in K3S


def test_load_balancer_follows_node_addresses():
    expression = """host: builtins.map (count: let cfg = (host.extendModules {
      modules = [({lib, ...}: { kepler.k3s.workerCount = lib.mkForce count; })];
    }).config; in {
      stream = cfg.services.nginx.streamConfig;
      relay = cfg.systemd.services.wazuh-syslog.serviceConfig.ExecStart or "";
    }) [1 4]"""
    streams = json.loads(subprocess.check_output(
        ["nix", "eval", "--json", ".#nixosConfigurations.kepler", "--apply", expression],
        cwd=ROOT, text=True,
    ))
    for count, config in zip((1, 4), streams, strict=True):
        stream = config["stream"]
        for name, port, addresses in [
            ("apiserver", 6443, range(11, 14)),
            ("ingress", 30444, range(21, 21 + count)),
            ("wazuh-agent", 31514, range(21, 21 + count)),
            ("wazuh-registration", 31515, range(21, 21 + count)),
        ]:
            block = stream.split(f"upstream k3s-{name} {{", 1)[1].split("}", 1)[0]
            assert [line.strip() for line in block.strip().splitlines()] == [
                f"server 10.250.0.{ip}:{port};" for ip in addresses
            ]
        assert "listen 6443; proxy_pass k3s-apiserver;" in stream
        assert "listen 443; proxy_pass k3s-ingress;" in stream
        assert "listen 192.168.10.250:1514; proxy_pass k3s-wazuh-agent;" in stream
        assert "listen 192.168.10.250:1515; proxy_pass k3s-wazuh-registration;" in stream
        assert "5514" not in stream and "30514" not in stream
        assert config["relay"].split()[2:] == [
            "192.168.10.250", "10.250.0.1", *[f"10.250.0.{i}" for i in range(21, 21 + count)]
        ]


def test_kepler_firewall_retains_wazuh_public_ports():
    for port in ("1514", "1515", "5514"):
        assert port in FIREWALL
