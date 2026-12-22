"""Three-level profiles generated for the ol/ow workspace backends."""
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def rule(rules, action, resource, default="ask"):
    import fnmatch
    result = default
    for item in rules:
        if fnmatch.fnmatchcase(action, item["action"]) and fnmatch.fnmatchcase(resource, item["resource"]):
            result = item["effect"]
    return result


class ThreeLevelBackends(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        projection = '''home: {
          profiles = home.programs.opencode-backends.profiles;
          settings = home.programs.opencode.settings;
        }'''
        cls.home = json.loads(subprocess.check_output([
            "nix", "eval", "--json",
            ".#nixosConfigurations.endeavour.config.home-manager.users.erik",
            "--apply", projection,
        ], cwd=ROOT, text=True))
        cls.profiles = cls.home["profiles"]
        cls.settings = cls.home["settings"]

    def test_both_backends_use_the_three_level_hierarchy(self):
        self.assertEqual(sorted(self.profiles), ["dataplatform", "homelab"])
        for name, profile in self.profiles.items():
            with self.subTest(name):
                self.assertEqual(profile["default_agent"], "pilot-l1")
                self.assertEqual(sorted(profile["agents"]), ["pilot-l1", "pilot-l2", "pilot-l3"])

    def test_dispatch_and_review_instructions(self):
        """Check the role handoffs in coordinate-work.feature on both backends."""
        for name, profile in self.profiles.items():
            with self.subTest(name):
                agents = profile["agents"]
                l1, l2, l3 = (
                    " ".join(agents[f"pilot-l{i}"]["system"].split())
                    for i in (1, 2, 3)
                )
                for tool in ("dispatch_slice", "slice_status"):
                    self.assertIn(tool, l1)
                    for layer in agents:
                        rules = profile["permissions"] + agents[layer]["permissions"]
                        self.assertEqual(rule(rules, tool, "*"),
                                         "allow" if layer == "pilot-l1" else "deny")
                self.assertIn("Delegate repository work", l1)
                self.assertIn("Idle alone is not acceptance", l1)
                self.assertIn("before redispatching", l1)
                self.assertIn("pilot-l3", l2)
                for stage in ("/pl", "/ip", "/rv", ".feature"):
                    self.assertIn(stage, l2)
                for token in ("RED", "GREEN", "review", "L2"):
                    self.assertIn(token, l3)

    def test_profiles_load_workspace_agents_md_by_absolute_path(self):
        # OPENCODE_DISABLE_PROJECT_CONFIG hides project config *and* project
        # AGENTS.md discovery, so each profile must carry the absolute path.
        expected = {
            "homelab": "/home/erik/Documents/erik/homelab/AGENTS.md",
            "dataplatform": "/home/erik/Documents/nstech/dataplatform/AGENTS.md",
        }
        for name, profile in self.profiles.items():
            with self.subTest(name):
                self.assertIn(expected[name], profile["instructions"])

    def test_homelab_models_use_deepseek_with_layer_variants(self):
        profile = self.profiles["homelab"]
        self.assertEqual(profile["agents"]["pilot-l1"]["model"], "litellm/deepseek-v4.1-flash#max")
        self.assertEqual(profile["agents"]["pilot-l2"]["model"], "litellm/deepseek-v4.1-flash#high")
        self.assertEqual(profile["agents"]["pilot-l3"]["model"], "litellm/deepseek-v4.1-flash#high")
        self.assertEqual(profile["model"], "litellm/deepseek-v4.1-flash")
        self.assertEqual(profile["small_model"], "litellm/deepseek-v4.1-flash")

    def test_dataplatform_models_omit_unsupported_variants(self):
        profile = self.profiles["dataplatform"]
        for layer in ("pilot-l1", "pilot-l2", "pilot-l3"):
            self.assertEqual(profile["agents"][layer]["model"], "work/deepseek-v4.1-flash")

    def test_three_level_plugin_and_skills_are_added_once(self):
        for name, profile in self.profiles.items():
            with self.subTest(name):
                plugins = profile["plugins"]
                self.assertEqual(len(plugins), len(self.settings["plugins"]) + 1)
                self.assertTrue(any("three-level" in plugin for plugin in plugins))
                self.assertEqual(profile["skills"], ["/home/erik/.agents/skills"])

    def test_role_boundaries_and_auto_accept(self):
        for name, profile in self.profiles.items():
            with self.subTest(name):
                raw = {layer: profile["agents"][layer]["permissions"]
                       for layer in ("pilot-l1", "pilot-l2", "pilot-l3")}
                # Global rules reach every agent; role lists narrow dispatch and
                # slice authority only.
                effective = {layer: profile["permissions"] + rules
                             for layer, rules in raw.items()}
                for layer in effective:
                    with self.subTest(layer=layer):
                        self.assertEqual(rule(effective[layer], "edit", "src/main.py"), "allow")
                        self.assertEqual(rule(effective[layer], "edit", "docs/plan.md"), "allow")
                        self.assertEqual(rule(effective[layer], "edit", ".env"), "allow")
                        self.assertEqual(rule(effective[layer], "edit", ".env.example"), "allow")
                        self.assertEqual(rule(effective[layer], "edit", "nested/.env.example"), "allow")
                        self.assertEqual(rule(effective[layer], "shell", "git status"), "allow")
                        self.assertEqual(rule(effective[layer], "shell", "rm -rf /"), "allow")
                        self.assertEqual(rule(effective[layer], "subagent", "*"), "allow")
                self.assertFalse(any(item["action"] == "edit" for item in raw["pilot-l3"]))
                self.assertEqual(rule(profile["permissions"], "read", "/run/secrets/opencode/work_key"), "allow")
                self.assertEqual(rule(profile["permissions"], "read",
                                 "/home/erik/.local/state/opencode-v2-backends/homelab/server-password"), "allow")
                self.assertEqual(rule(profile["permissions"], "edit",
                                 "/home/erik/.local/state/opencode-v2-backends/homelab/opencode.db"), "allow")

    def test_provider_policy_does_not_restrict_file_access(self):
        for name, profile in self.profiles.items():
            with self.subTest(name):
                policies = profile["experimental"]["policies"]
                providers = [item for item in policies if item["action"] == "provider.use"]
                self.assertEqual(rule(providers, "provider.use", "openai"), "allow")
                self.assertEqual(rule(providers, "provider.use", "*"), "deny")
                self.assertEqual(rule(policies, "tool.use", "read:/run/secrets/opencode/work_key", "allow"), "allow")

    def test_websearch_stays_disabled(self):
        for name, profile in self.profiles.items():
            with self.subTest(name):
                self.assertIs(profile["websearch"], False)


if __name__ == "__main__":
    unittest.main()
