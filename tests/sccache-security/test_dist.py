import json
import os
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class DistributedRust(unittest.TestCase):
    def test_kepler_client(self):
        host = (ROOT / "modules/hosts/kepler/default.nix").read_text()
        self.assertIn("m.nixos.sccache-client", host)
        self.assertIn("programs.sccacheClient.enable = true;", host)
        self.assertIn("nix.distributedBuildsOrion.enable = true;", host)

    def test_enrolled_hosts(self):
        with tempfile.TemporaryDirectory() as folder:
            secrets = Path(folder) / "secrets/sops"
            secrets.mkdir(parents=True)
            for name in ("kepler", "orion", "apollo"):
                (secrets / f"sccache-{name}.yaml").touch()
            hosts = json.loads(subprocess.check_output(
                ["nix", "eval", "--impure", "--json", "-f",
                 str(Path(__file__).with_name("dist.nix"))],
                env={**os.environ, "FIXTURE": folder},
            ))
        client, primary = hosts["kepler"], hosts["orion"]
        self.assertTrue(client["command"])
        defaults = client["defaults"]
        self.assertTrue(defaults["RUSTC_WRAPPER"].endswith("/bin/sccache"))
        self.assertEqual(defaults["CARGO_BUILD_JOBS"], "4")
        self.assertEqual(defaults["CARGO_INCREMENTAL"], "0")
        for worker in ("orion", "apollo"):
            self.assertEqual(hosts[worker]["defaults"], {})
        self.assertEqual(client["directPut"], "true")
        self.assertEqual(client["ports"], [])
        self.assertEqual(primary["foreground"], "1")
        self.assertCountEqual(primary["ports"], [10501, 10600])
        self.assertEqual(hosts["apollo"]["ports"], [10501])
        scheduler = tomllib.loads(primary["templates"]["sccache-scheduler"])
        dist = tomllib.loads(client["templates"]["sccache-client"])["dist"]
        self.assertEqual(dist["auth"], scheduler["client_auth"])
        self.assertEqual(dist["auth"]["type"], "token")
        self.assertEqual(scheduler["server_auth"]["type"], "jwt_hs256")
        self.assertEqual(dist["scheduler_url"], "http://" + scheduler["public_addr"])
        fleet = json.loads((ROOT / "fleet.json").read_text())["hosts"]
        for name in ("orion", "apollo"):
            server = tomllib.loads(hosts[name]["templates"]["sccache-server"])
            self.assertEqual(server["public_addr"], fleet[name]["tailscaleIp"] + ":10501")
            self.assertEqual(server["scheduler_url"], dist["scheduler_url"])
            self.assertEqual(server["scheduler_auth"]["type"], "jwt_token")
            self.assertEqual(server["builder"]["type"], "overlay")
            self.assertIn("size=16G", hosts[name]["worker"])
