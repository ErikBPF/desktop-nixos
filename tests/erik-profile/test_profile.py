"""Shared Erik profile keeps SSH and sops ownership on both hosts."""
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
SHARED = {
    "nixvim",
    "codex",
    "opencode",
    "claude-code",
    "goose-cli",
    "hermes-agent",
    "pi",
    "pi-harness",
    "deepseek-harness",
    "herdr",
    "tuicr",
}


class ErikProfile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = json.loads(subprocess.check_output([
            "nix", "eval", "--json", ".#nixosConfigurations", "--apply", '''hosts: {
              endeavour.sops = hosts.endeavour.config.home-manager.users.erik.sops;
              endeavour.files = builtins.attrNames hosts.endeavour.config.home-manager.users.erik.home.file;
              endeavour.packages = map (p: p.name or "") hosts.endeavour.config.home-manager.users.erik.home.packages;
              kepler.sops = hosts.kepler.config.home-manager.users.erik.sops;
              kepler.files = builtins.attrNames hosts.kepler.config.home-manager.users.erik.home.file;
              kepler.packages = map (p: p.name or "") hosts.kepler.config.home-manager.users.erik.home.packages;
              kepler.home = hosts.kepler.config.users.users.erik.home;
              kepler.fileSystems = hosts.kepler.config.fileSystems;
              kepler.storeDirs = let
                service = hosts.kepler.config.systemd.services.kepler-agent-store-dirs;
              in {
                unitConfig = service.unitConfig;
                requires = service.requires;
                after = service.after;
                type = service.serviceConfig.Type;
                remainAfterExit = service.serviceConfig.RemainAfterExit;
                script = service.script;
              };
              kepler.backends = map (name:
                hosts.kepler.config.home-manager.users.erik.systemd.user.services.${name}.Service.ExecStartPre
              ) ["opencode-homelab" "opencode-dataplatform"];
            }'''], cwd=ROOT, text=True))

    def test_ssh_private_keys_are_sops_owned_on_both_hosts(self):
        for host in ("endeavour", "kepler"):
            sops = self.config[host]["sops"]
            for name in ("id_ed25519", "id_rsa"):
                secret = sops["secrets"][name]
                self.assertTrue(secret["path"].endswith("/.ssh/" + name))
                self.assertEqual(secret["mode"], "0400")
            self.assertTrue(sops["age"]["keyFile"].endswith("/.config/sops/age/keys.txt"))
            self.assertFalse(
                [path for path in self.config[host]["files"] if path.startswith(".ssh/id")],
                f"{host}: home.file must not compete with sops for SSH keys",
            )

    def test_vault_agent_never_renders_ssh(self):
        source = (ROOT / "modules/services/erik-vault-agent.nix").read_text()
        self.assertNotIn(".ssh", source)
        self.assertIn('secret/data/users/erik/github', source)
        self.assertIn('destination = "${home}/.config/gh/hosts.yml"', source)
        self.assertIn('perms = "0600"', source)

    def test_shared_agent_tooling_is_present_on_both_hosts(self):
        for host in ("endeavour", "kepler"):
            names = set(self.config[host]["packages"])
            missing = {
                expected
                for expected in SHARED
                if not any(name == expected or name.startswith(expected + "-") for name in names)
            }
            self.assertFalse(missing, f"{host} missing {sorted(missing)}")


    def test_kepler_opencode_store_is_bound_to_fast_pool(self):
        target = self.config["kepler"]["home"] + "/.local/share/opencode-v2-backends"
        entry = self.config["kepler"]["fileSystems"].get(target)
        self.assertIsNotNone(entry, f"kepler does not mount {target}")
        self.assertEqual(entry["device"], "/fast/agent/erik/opencode/v2")
        self.assertEqual(entry["fsType"], "none")
        self.assertIn("bind", entry["options"])
        self.assertIn(
            "nofail",
            entry["options"],
            "a missing fast pool must not block boot",
        )
        self.assertIn(
            "x-systemd.requires-mounts-for=/fast",
            entry["options"],
            "the bind must order after the fast pool mount",
        )
        self.assertIn(
            "x-systemd.requires=kepler-agent-store-dirs.service",
            entry["options"],
            "the bind must wait for the source directory unit",
        )
        dirs = self.config["kepler"]["storeDirs"]
        self.assertFalse(dirs["unitConfig"]["DefaultDependencies"])
        self.assertEqual(dirs["requires"], ["fast.mount"])
        self.assertEqual(dirs["after"], ["fast.mount"])
        self.assertEqual(dirs["type"], "oneshot")
        self.assertTrue(dirs["remainAfterExit"])
        script = dirs["script"]
        self.assertIn("ensure /fast/agent 0755 root root", script)
        self.assertIn("ensure /fast/agent/erik 0755 root root", script)
        self.assertIn("ensure /fast/agent/erik/opencode 0755 root root", script)
        self.assertIn("ensure /fast/agent/erik/opencode/v2 0700 erik users", script)
        self.assertIn("[ -L \"$path\" ]", script)
        self.assertIn("[ ! -d \"$path\" ]", script)
        self.assertIn("ensure /home/erik/.local 0755 erik users", script)
        self.assertIn("ensure /home/erik/.local/share 0755 erik users", script)
        self.assertIn(
            "ensure /home/erik/.local/share/opencode-v2-backends 0700 erik users",
            script,
        )
        doc = (ROOT / "docs/behaviors/kepler-persistent-shell/one-pager.md").read_text()
        self.assertIn(
            "home-erik-.local-share-opencode\\x2dv2\\x2dbackends.mount",
            doc,
            "document the recovery step for a pool that recovers after boot",
        )
        self.assertIn("systemctl --user restart opencode-homelab opencode-dataplatform", doc)
        for entries in self.config["kepler"]["backends"]:
            entries = entries if isinstance(entries, list) else [entries]
            self.assertTrue(
                any("mountpoint -q" in str(entry) and "opencode-v2-backends" in str(entry) for entry in entries),
                "each backend must refuse to start without the bind mount",
            )


if __name__ == "__main__":
    unittest.main()
