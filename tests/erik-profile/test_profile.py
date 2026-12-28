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
            "nix", "eval", "--json", ".#nixosConfigurations", "--apply", '''hosts: let
              tools = host: {
                groups = host.config.users.users.erik.extraGroups;
                variables = builtins.attrNames host.config.environment.sessionVariables;
                scoped = map (p: p.name) (builtins.filter (p:
                  builtins.elem (p.name or "") ["gh" "devenv"] && (p.meta.priority or 5) < 5)
                  host.config.environment.systemPackages);
                direnv = host.config.home-manager.users.erik.programs.direnv.stdlib;
                packages = map (p: p.pname or "") host.config.environment.systemPackages;
              };
            in {
              discovery.groups = hosts.discovery.config.users.users.erik.extraGroups;
              challenger.tools = tools hosts.challenger;
              challenger.conditions = let
                h = hosts.challenger.config.home-manager.users.erik;
                services = h.systemd.user.services;
              in {
                graphify = map (p: p.name) (builtins.filter
                  (p: builtins.match "graphify(-.*)?" (p.name or "") != null)
                  h.home.packages);
                backends = map (name: let s = services."opencode-${name}"; in {
                  directory = s.Service.WorkingDirectory;
                  condition = s.Unit.ConditionPathIsDirectory or null;
                }) ["homelab" "dataplatform"];
                vault = services.obsidian-vault-sync.Unit.ConditionPathExists or null;
                home = h.home.homeDirectory;
              };
              endeavour.tools = tools hosts.endeavour;
              kepler.tools = tools hosts.kepler;
              endeavour.sops = hosts.endeavour.config.home-manager.users.erik.sops;
              endeavour.files = builtins.attrNames hosts.endeavour.config.home-manager.users.erik.home.file;
              endeavour.packages = map (p: p.name or "") hosts.endeavour.config.home-manager.users.erik.home.packages;
              kepler.sops = hosts.kepler.config.home-manager.users.erik.sops;
              kepler.files = builtins.attrNames hosts.kepler.config.home-manager.users.erik.home.file;
              kepler.packages = map (p: p.name or "") hosts.kepler.config.home-manager.users.erik.home.packages;
              kepler.manager = let
                c = hosts.kepler.config;
                unit = "user@${toString c.users.users.erik.uid}.service";
              in {
                inherit unit;
                generated = builtins.hasAttr unit c.systemd.units;
                dropins = map (p: p.drvPath)
                  (builtins.filter (p: p.name == "opencode.conf") c.systemd.packages);
              };
              kepler.backends = builtins.mapAttrs (_: unit: {
                inherit (unit.Service) Environment;
                pre = unit.Service.ExecStartPre or [];
              }) (builtins.intersectAttrs {
                opencode-homelab = null;
                opencode-dataplatform = null;
              } hosts.kepler.config.home-manager.users.erik.systemd.user.services);
            }'''], cwd=ROOT, text=True))

    def test_graphify_exposes_only_the_cli_package(self):
        self.assertEqual(self.config["challenger"]["conditions"]["graphify"], ["graphify-cli"])

    def test_backend_start_requires_its_project_directory(self):
        for unit in self.config["challenger"]["conditions"]["backends"]:
            self.assertEqual(unit["condition"], unit["directory"])

    def test_sync_requires_an_initialized_vault(self):
        conditions = self.config["challenger"]["conditions"]
        self.assertEqual(conditions["vault"], conditions["home"] + "/Documents/erik/obsidian/vault/.git")

    def test_docker_access_stays_with_discovery(self):
        self.assertEqual(self.config["discovery"]["groups"].count("docker"), 1)
        for host in ("challenger", "endeavour", "kepler"):
            self.assertNotIn("docker", self.config[host]["tools"]["groups"], host)

    def test_workstation_github_commands_and_direnv(self):
        for host in ("challenger", "endeavour", "kepler"):
            tools = self.config[host]["tools"]
            self.assertCountEqual(tools["scoped"], ["gh", "devenv"])
            self.assertIn("project_github", tools["direnv"])

    def test_shared_language_tools(self):
        for host in ("endeavour", "kepler"):
            tools = self.config[host]["tools"]
            self.assertNotIn("GOROOT", tools["variables"], host)
            self.assertNotIn("GOTOOLDIR", tools["variables"], host)
            for variable in ("JAVA_HOME", "JDK_HOME", "DOTNET_ROOT"):
                self.assertIn(variable, tools["variables"], host)
            self.assertIn("jdt-language-server", tools["packages"], host)
            self.assertNotIn("java-language-server", tools["packages"], host)
            self.assertNotIn("spark", tools["packages"], host)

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
        self.assertIn('accountTemplate "personal" "ErikBPF"', source)
        self.assertIn('accountTemplate "work" "erikbogado-nstech"', source)

    def test_shared_agent_tooling_is_present_on_both_hosts(self):
        for host in ("endeavour", "kepler"):
            names = set(self.config[host]["packages"])
            missing = {
                expected
                for expected in SHARED
                if not any(name == expected or name.startswith(expected + "-") for name in names)
            }
            self.assertFalse(missing, f"{host} missing {sorted(missing)}")

    def test_kepler_waits_for_fast_before_starting_user_services(self):
        manager = self.config["kepler"]["manager"]
        self.assertFalse(manager["generated"], "instance overrides can shadow the user@ template")
        self.assertEqual(len(manager["dropins"]), 1)
        # Building the entire unit tree would also build every Home Manager package.
        package = subprocess.check_output([
            "nix", "build", "--no-link", "--print-out-paths", manager["dropins"][0] + "^out",
        ], cwd=ROOT, text=True).strip()
        directory = Path(package) / "lib/systemd/system" / (manager["unit"] + ".d")
        self.assertFalse((directory / "overrides.conf").exists(), "would shadow user@.service.d/overrides.conf")
        lines = (directory / "opencode.conf").read_text().splitlines()
        self.assertIn("After=fast.mount", lines)
        self.assertIn("Wants=fast.mount", lines)
        self.assertNotIn("Requires=fast.mount", lines)

    def test_kepler_opencode_uses_fast_pool_directly(self):
        for project in ("homelab", "dataplatform"):
            service = self.config["kepler"]["backends"][f"opencode-{project}"]
            directory = f"/fast/agent/erik/opencode/v2/{project}"
            self.assertIn(f"XDG_DATA_HOME={directory}", service["Environment"])
            self.assertIn(f"OPENCODE_DB={directory}/opencode.db", service["Environment"])
            self.assertIn(
                f"XDG_STATE_HOME=/home/erik/.local/state/opencode-v2-backends/{project}",
                service["Environment"],
            )
            checks = service["pre"]
            self.assertIn(f"test -f {directory}/opencode.db", checks[0])
            self.assertIn(f"test -s {directory}/opencode.db", checks[1])
            self.assertIn(f"realpath -e {directory}/opencode.db", checks[2])
            self.assertIn(f"findmnt --target {directory}/opencode.db -nro TARGET,SOURCE,FSTYPE", checks[3])
            self.assertIn('= "/fast fast-pool/data zfs"', checks[3])


if __name__ == "__main__":
    unittest.main()
