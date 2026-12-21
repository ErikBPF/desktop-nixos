import json, pathlib, subprocess, unittest

ROOT=pathlib.Path(__file__).resolve().parents[2]

def nix(*args,check=True):
    return subprocess.run(["nix",*args],cwd=ROOT,text=True,capture_output=True,check=check)

class FleetDnsEvalTest(unittest.TestCase):
    def value(self,host,path,raw=False):
        flag="--raw" if raw else "--json"
        output=nix("eval",flag,f".#nixosConfigurations.{host}.config.{path}").stdout
        return output if raw else json.loads(output)

    def test_generated_corefiles(self):
        kepler=self.value("kepler","services.coredns.config",True)
        self.assertIn("bind 192.168.10.230",kepler);self.assertIn("template IN AAAA",kepler)
        self.assertNotIn("bind enp5s0",kepler)
        self.assertIn("forward . 192.168.10.210 1.1.1.1 9.9.9.9",kepler)
        self.assertIn("policy sequential",kepler);self.assertNotIn("\n  log\n",kepler)
        vanguard=self.value("vanguard","services.coredns.config",True)
        address = json.loads((ROOT / "fleet.json").read_text())["hosts"]["vanguard"]["tailscaleIp"]
        bindings = {line.strip() for line in vanguard.splitlines() if line.strip().startswith("bind ")}
        self.assertEqual(bindings, {f"bind {address}"})
        self.assertIn("\n  log\n", vanguard)
        self.assertNotIn("policy sequential",vanguard)

    def test_monitoring_records_override_the_discovery_wildcard(self):
        for host in ("kepler", "vanguard"):
            corefile=self.value(host,"services.coredns.config",True)
            for name in ("grafana", "prometheus"):
                marker=f"{name}.homelab.pastelariadev.com {{"
                self.assertIn(marker,corefile)
                block=corefile.split(marker,1)[1].split("\n}\n",1)[0]
                self.assertIn("192.168.10.250",block)

    def test_firewall_and_service_are_interface_scoped(self):
        self.assertEqual(self.value("kepler","networking.firewall.interfaces.enp5s0.allowedTCPPorts"),[53])
        self.assertEqual(self.value("kepler","networking.firewall.interfaces.enp5s0.allowedUDPPorts"),[53])
        self.assertIn("network-online.target",self.value("kepler","systemd.services.coredns.after"))
        self.assertIn(53,self.value("vanguard","networking.firewall.interfaces.tailscale0.allowedTCPPorts"))
        self.assertIn(53,self.value("vanguard","networking.firewall.interfaces.tailscale0.allowedUDPPorts"))
        self.assertIn("tailscaled.service",self.value("vanguard","systemd.services.coredns.after"))

    def test_discovery_prefers_nonself_kepler_dns(self):
        self.assertEqual(self.value("discovery","networking.nameservers"),["192.168.10.230","192.168.10.210"])

    def test_kepler_keeps_lan_replies_off_tailscale(self):
        self.assertEqual(self.value("kepler","services.tailscale.extraSetFlags"),["--accept-dns=true","--accept-routes=false"])

    def rejected(self,module):
        expression='''let f=builtins.getFlake (toString ./.); c=f.nixosConfigurations.kepler.extendModules { modules=[({lib,...}: { %s })]; }; in c.config.system.build.toplevel.drvPath'''%module
        result=nix("eval","--impure","--expr",expression,check=False)
        self.assertNotEqual(result.returncode,0,result.stdout)

    def test_invalid_interface_empty_and_public_first_are_rejected(self):
        self.rejected('services.fleetDns.interface = lib.mkForce "eth0";')
        self.rejected('services.fleetDns.upstream = lib.mkForce [];')
        self.rejected('services.fleetDns.upstream = lib.mkForce ["1.1.1.1" "9.9.9.9"];')

if __name__=="__main__":unittest.main()
