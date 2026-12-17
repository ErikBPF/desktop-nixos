"""Run: python3 -m unittest discover -s tests/syncthing-ignore"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
OPTIONS = """hosts: builtins.mapAttrs (_: host: let c = host.config; in {
  rules = c.systemd.tmpfiles.rules;
  triggers = c.systemd.services.syncthing.restartTriggers;
  after = c.systemd.services.syncthing.after;
}) { inherit (hosts) discovery kepler pathfinder endeavour; }"""


class IgnoreActivation(unittest.TestCase):
    def test_every_deployed_ignore_restarts_after_tmpfiles(self):
        hosts = json.loads(subprocess.check_output(
            ["nix", "eval", "--json", ".#nixosConfigurations", "--apply", OPTIONS],
            cwd=ROOT, text=True,
        ))
        for name, host in hosts.items():
            with self.subTest(host=name):
                targets = {r.split()[-1] for r in host["rules"]
                           if r.startswith("L+ ") and ".stignore " in r}
                self.assertTrue(targets)
                self.assertTrue(targets <= set(host["triggers"]))
                self.assertIn("systemd-tmpfiles-resetup.service", host["after"])

    def test_syncthing_is_removed_from_apollo_and_orion(self):
        topology = (ROOT / "modules/services/syncthing-fleet.nix").read_text()
        self.assertNotIn("    apollo = {", topology)
        self.assertNotIn("    orion = {", topology)
        cleanups = {
            "apollo": {"/Documents/.stignore": "syncthing-apollo-ignore"},
            "orion": {
                "/Downloads/.stignore": "stignore",
                "/Documents/.stignore": "syncthing-orion-ignore",
                "/.kube/.stignore": "stignore",
                "/tofu-state-backup/.stignore": "stignore-sync-all",
            },
        }
        for host, paths in cleanups.items():
            config = (ROOT / f"modules/hosts/{host}/default.nix").read_text()
            with self.subTest(host=host):
                self.assertNotIn(f"m.nixos.{host}-syncthing", config)
                self.assertIn("system.activationScripts.retireSyncthingIgnoreLinks", config)
                self.assertIn("scripts/retire-syncthing-stignore.sh", config)
                self.assertIn("runuser -u ${config.username}", config)
                for path, expected in paths.items():
                    pair = f'"/home/${{config.username}}{path}" {expected}'
                    self.assertIn(pair, config)
        self.assertFalse((ROOT / "modules/common/stignore-apollo-repositories").exists())
        self.assertFalse((ROOT / "modules/common/stignore-orion-retained").exists())


if __name__ == "__main__":
    unittest.main()
