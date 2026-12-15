"""Bind independent-window and safe-transition scenarios to evaluated Nix."""
import http.server
import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SESSIONS = {}
for prefix, workspace in (("w", 2), ("l", 7)):
    SESSIONS.update({f"{prefix}{i}": workspace for i in range(1, 9)})

class Configuration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        expression = '''c: let h = c.home-manager.users.erik; in {
          units = builtins.listToAttrs (map (name: {
            inherit name; value = h.systemd.user.services.${name};
          }) (builtins.filter (name: builtins.match "(desktop-.*|opencode-.*|tmux-save.*)" name != null)
            (builtins.attrNames h.systemd.user.services)));
          timers = h.systemd.user.timers;
          linger = c.users.users.erik.linger;
          projects = h.homelab.desktopWorkspaces.projects;
          rules = h.wayland.windowManager.hyprland.settings.window_rule;
          workspaceRules = h.wayland.windowManager.hyprland.settings.workspace_rule;
          lua = h.xdg.configFile."hypr/hyprland.lua".text;
          binds = h.wayland.windowManager.hyprland.settings.bind;
          hooks = h.wayland.windowManager.hyprland.settings.on;
          terminal = h.wayland.windowManager.hyprland.settings.terminal;
          ghostty = toString h.programs.ghostty.package;
          keplerShortcuts = map toString (builtins.filter (p: p.name == "sk") h.home.packages);
          editor = h.wayland.windowManager.hyprland.settings.terminalEditor or {};
          yazi = h.wayland.windowManager.hyprland.settings.fileManagerTui;
          opencode = toString h.programs.opencode.package;
          opencodeWrapper = toString (builtins.head (builtins.filter (p: p.name == "opencode") h.home.packages));
          opencodeConfig = toString h.xdg.configFile."opencode/opencode.json".source;
          home = h.home.homeDirectory;
          configHome = h.xdg.configHome;
          dataHome = h.xdg.dataHome;
          stateHome = h.xdg.stateHome;
          cacheHome = h.xdg.cacheHome;
          legacyPrivacy = h.home.activation.protectLegacyOpencodeHomelab or null;
          legacyRtkRetirement = h.home.activation.retireLegacyOpencodeRtk or null;
          wrappers = map (p: { name = p.name; path = toString p; drv = p.drvPath; })
            (builtins.filter (p: builtins.elem p.name ["ol" "ow" "opencode-backend-homelab" "opencode-backend-dataplatform"])
              h.home.packages);
        }'''
        result = subprocess.run(["nix", "eval", "--json",
            ".#nixosConfigurations.endeavour.config", "--apply", expression],
            cwd=ROOT, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        cls.config = json.loads(result.stdout)
        override = subprocess.run(["nix", "eval", "--json", "--impure", "--expr",
            '''let f = builtins.getFlake (toString ./.); c = f.nixosConfigurations.endeavour.extendModules {
              modules = [{home-manager.users.erik.homelab.desktopWorkspaces.homelabDirectory = "/srv/homelab";}];
            }; in c.config.home-manager.users.erik.homelab.desktopWorkspaces.projects'''],
            cwd=ROOT, capture_output=True, text=True)
        if override.returncode:
            raise RuntimeError(override.stderr)
        cls.override_projects = json.loads(override.stdout)

    def test_activation_secures_only_existing_legacy_homelab_database(self):
        activation = self.config["legacyPrivacy"]
        self.assertIsNotNone(activation, "permission-only legacy homelab activation missing")
        self.assertIn("writeBoundary", activation["after"])
        with tempfile.TemporaryDirectory(prefix="opencode-legacy-mode-contract-") as temporary:
            home = Path(temporary) / "home"
            database = Path(self.config["dataHome"].replace(self.config["home"], str(home))) / "opencode/opencode-homelab.db"
            work_database = database.with_name("opencode-dataplatform.db")
            script = activation["data"].replace(self.config["home"], str(home))
            def activate():
                result = subprocess.run(["bash", "-euc", 'run() { "$@"; };\n' + script],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "", "activation must not print database data")
            activate()
            self.assertFalse(database.exists(), "activation must not create an absent V1 database")
            database.parent.mkdir(parents=True)
            database.write_bytes(b"synthetic legacy homelab history")
            database.chmod(0o644)
            work_database.write_bytes(b"synthetic legacy dataplatform history")
            work_database.chmod(0o600)
            before = database.stat()
            work_before = work_database.stat()
            for _ in range(2):
                activate()
                after = database.stat()
                self.assertEqual(after.st_mode & 0o777, 0o600)
                self.assertEqual((after.st_ino, after.st_size, after.st_mtime_ns),
                                 (before.st_ino, before.st_size, before.st_mtime_ns))
                self.assertEqual(work_database.stat(), work_before, "dataplatform metadata must stay untouched")

    def test_native_v2_backends_have_isolated_state_and_no_desktop_lifecycle(self):
        units = self.config["units"]
        roots = set()
        for project in ("homelab", "dataplatform"):
            name = f"opencode-{project}"
            self.assertTrue(name in units, f"native V2 backend missing: {name}")
            unit = units[name]
            self.assertNotEqual(unit["Unit"].get("X-SwitchMethod"), "keep-old")
            triggers = unit["Unit"].get("X-Restart-Triggers")
            self.assertEqual(triggers[0], self.config["opencodeConfig"])
            self.assertEqual(len(triggers), 2, "legacy retirement must refresh cached plugin inventory")
            self.assertEqual(triggers[1], shlex.split(self.config["legacyRtkRetirement"]["data"])[1])
            self.assertFalse(unit["Unit"].get("PartOf"))
            self.assertFalse(unit["Unit"].get("BindsTo"))
            self.assertEqual(unit["Install"]["WantedBy"], ["default.target"])
            self.assertEqual(unit["Service"]["UMask"], "0077")
            environment = dict(item.split("=", 1) for item in unit["Service"]["Environment"])
            self.assertEqual(environment.get("OPENCODE_DISABLE_CLAUDE_CODE"), "1")
            self.assertEqual(environment["OPENCODE_DB"],
                             f'{self.config["dataHome"]}/opencode-v2-backends/{project}/opencode.db')
            for variable, root in (("XDG_DATA_HOME", "dataHome"), ("XDG_STATE_HOME", "stateHome"),
                                   ("XDG_CACHE_HOME", "cacheHome")):
                path = environment[variable]
                self.assertEqual(path, f'{self.config[root]}/opencode-v2-backends/{project}')
                self.assertTrue(Path(path).is_absolute())
                roots.add((variable, path))
            self.assertTrue(environment["PATH"].startswith("/run/wrappers/bin:"))
            for existing in ("desktop-tmux", "desktop-session-homelab-code", "desktop-session-dataplatform-code"):
                self.assertTrue(units[existing]["Service"]["Environment"][0].startswith("PATH=/run/wrappers/bin:"))
        self.assertEqual(len(roots), 6)

    def test_legacy_rtk_retirement_preserves_unknown_files_and_backup(self):
        activation = self.config["legacyRtkRetirement"]
        self.assertIsNotNone(activation, "guarded legacy RTK retirement missing")
        self.assertIn("writeBoundary", activation["after"])
        self.assertIn("reloadSystemd", activation["before"], "retire legacy before refreshing backend inventory")
        script_path = Path(shlex.split(activation["data"])[1])
        build = subprocess.run(["nix", "build", "--no-link", "--impure", "--expr",
            '''let f = builtins.getFlake (toString ./.); in builtins.elemAt
            f.nixosConfigurations.endeavour.config.home-manager.users.erik.systemd.user.services.opencode-homelab.Unit.X-Restart-Triggers 1''',
            "--builders", ""], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stderr)
        original = Path(subprocess.check_output(["nix", "eval", "--raw", "--impure", "--expr",
            'let f = builtins.getFlake (toString ./.); in toString (f.inputs.opencode-flake + "/plugins/rtk.ts")'],
            cwd=ROOT, text=True).strip())
        known = original.read_bytes()
        with tempfile.TemporaryDirectory(prefix="opencode-legacy-plugin-") as temporary:
            home = Path(temporary) / "home"
            legacy = Path(self.config["configHome"].replace(self.config["home"], str(home))) / "opencode/plugins/rtk.ts"
            backup = Path(self.config["stateHome"].replace(self.config["home"], str(home))) / "opencode-v2-migration/rtk-v1.ts"
            script = script_path.read_text().replace(self.config["home"], str(home))
            # Substitute only the immutable-store guard prefix for disposable fixture targets.
            store = Path(temporary) / "store"
            store.mkdir()
            script = script.replace("/nix/store/*", str(store) + "/*")
            known_target = store / "known-rtk.ts"
            known_target.write_bytes(known)
            unknown_target = store / "custom-rtk.ts"
            unknown_target.write_text("custom plugin")
            def activate():
                result = subprocess.run(["bash", "-euc", script], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "", "retirement must not hide a failed command")
            activate()
            self.assertFalse(backup.exists())
            legacy.parent.mkdir(parents=True)
            legacy.write_bytes(known)
            activate()
            self.assertTrue(legacy.is_file(), "regular files must be left untouched")
            legacy.unlink()
            legacy.symlink_to(unknown_target)
            activate()
            self.assertTrue(legacy.is_symlink(), "unknown symlink contents must be left untouched")
            legacy.unlink()
            outside_store = Path(temporary) / "known-rtk.ts"
            outside_store.write_bytes(known)
            legacy.symlink_to(outside_store)
            activate()
            self.assertTrue(legacy.is_symlink(), "non-store symlink must be left untouched")
            legacy.unlink()
            legacy.symlink_to(known_target)
            backup.parent.mkdir(parents=True)
            backup.symlink_to(unknown_target)
            activate()
            self.assertTrue(legacy.is_symlink())
            self.assertEqual(unknown_target.read_text(), "custom plugin")
            backup.unlink()
            backup.write_text("existing recovery data")
            backup.chmod(0o600)
            activate()
            self.assertTrue(legacy.is_symlink())
            self.assertEqual(backup.read_text(), "existing recovery data")
            backup.unlink()
            backup.write_bytes(known)
            backup.chmod(0o644)
            activate()
            self.assertTrue(legacy.is_symlink(), "insecure existing backup must preserve legacy")
            self.assertEqual(backup.stat().st_mode & 0o777, 0o644)
            backup.unlink()
            activate()
            self.assertFalse(legacy.is_symlink())
            self.assertEqual(backup.read_bytes(), known)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            activate()
            self.assertEqual(backup.read_bytes(), known)

    def test_backend_credentials_routing_and_native_client_forwarding(self):
        for project in ("homelab", "dataplatform"):
            self.assertTrue(f"opencode-{project}" in self.config["units"], "backend needed before wrapper checks")
        wrappers = {p["name"]: p for p in self.config["wrappers"]}
        expected = {"ol", "ow", "opencode-backend-homelab", "opencode-backend-dataplatform"}
        self.assertEqual(set(wrappers), expected)
        build = subprocess.run(["nix", "build", "--no-link", "--builders", "", *[p["drv"] + "^out" for p in wrappers.values()]],
                               cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stderr)
        with tempfile.TemporaryDirectory(prefix="opencode-wrapper-contract-") as temporary:
            root = Path(temporary)
            stub = root / "opencode"
            stub.write_text(f"#!{sys.executable}\n" + '''import json, os, sys
print(json.dumps({"args": sys.argv[1:], "password": bool(os.environ.get("OPENCODE_PASSWORD")),
    "keys": {key: os.environ.get(key) == "fixture-scoped-key" for key in
             ("OPENCODE_LITELLM_KEY", "OPENCODE_WORK_KEY") if key in os.environ},
    "config": json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT", "{}")),
    "configDir": os.environ.get("OPENCODE_CONFIG_DIR"),
    "gh": os.environ.get("GH_CONFIG_DIR"),
    "ambient": any(k in os.environ for k in ("GH_TOKEN", "GITHUB_TOKEN")),
    "projectDisabled": os.environ.get("OPENCODE_DISABLE_PROJECT_CONFIG"),
    "l2Model": os.environ.get("OPENCODE_THREE_LEVEL_L2_MODEL"),
    "db": os.environ.get("OPENCODE_DB")}))
''')
            stub.chmod(0o700)
            secrets = root / "secrets"
            secrets.mkdir()
            environment = {key: value for key, value in os.environ.items()
                           if not key.startswith(("OPENCODE_", "XDG_"))}
            environment["HOME"] = str(root / "home")
            environment.update(GH_TOKEN="ambient", GITHUB_TOKEN="ambient")
            environment["OPENCODE_LITELLM_KEY"] = "inherited-not-sanctioned"
            environment["OPENCODE_WORK_KEY"] = "inherited-not-sanctioned"
            def run(name, args=(), service_environment=(), cwd=None):
                script = Path(wrappers[name]["path"]) / "bin" / name
                text = script.read_text()
                wrapper = self.config["opencodeWrapper"] + "/bin/opencode"
                package = self.config["opencode"] + "/bin/opencode"
                if name in ("ol", "ow"):
                    self.assertIn(wrapper, text)
                    self.assertNotIn(package, text)
                    wrapper_text = (Path(self.config["opencodeWrapper"]) / "bin/opencode").read_text()
                    self.assertIn("FORCE_HYPERLINK=1", wrapper_text)
                    self.assertIn("[ -t 1 ]", wrapper_text)
                else:
                    self.assertIn(package, text)
                    self.assertNotIn(wrapper, text)
                text = text.replace(self.config["home"], environment["HOME"])
                text = text.replace(wrapper, str(stub))
                text = text.replace(package, str(stub))
                text = text.replace("/run/secrets/opencode", str(secrets))
                candidate = root / name
                candidate.write_text(text)
                candidate.chmod(0o700)
                env = dict(environment)
                env.update(item.replace(self.config["home"], environment["HOME"]).split("=", 1)
                           for item in service_environment)
                if name in ("ol", "ow") and cwd is None:
                    for project in self.config["projects"]:
                        checkout = Path(project["localDirectory"].replace(self.config["home"], environment["HOME"]))
                        nested = checkout / "worktrees" / "branch"
                        nested.mkdir(parents=True, exist_ok=True)
                        for directory in (checkout, nested):
                            blocked = subprocess.run([str(candidate)], env=env, cwd=directory, capture_output=True, text=True)
                            self.assertNotEqual(blocked.returncode, 0)
                            self.assertIn("standalone opencode", blocked.stderr)
                            self.assertFalse(blocked.stdout)
                result = subprocess.run([str(candidate), *args], env=env, cwd=cwd, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)
            for project, client, port, provider, key_file, key_variable, directory in (
                ("homelab", "ol", 4096, "litellm", "litellm_key", "OPENCODE_LITELLM_KEY", "Documents/erik/homelab"),
                ("dataplatform", "ow", 4097, "work", "work_key", "OPENCODE_WORK_KEY", "Documents/nstech/dataplatform")):
                service = self.config["units"][f"opencode-{project}"]["Service"]
                native_env = dict(environment)
                native_env.update(item.replace(self.config["home"], environment["HOME"]).split("=", 1)
                                  for item in service["Environment"])
                for selector, expected_path in (("db", native_env["OPENCODE_DB"]),
                    ("data", native_env["XDG_DATA_HOME"] + "/opencode"),
                    ("state", native_env["XDG_STATE_HOME"] + "/opencode"),
                    ("cache", native_env["XDG_CACHE_HOME"] + "/opencode")):
                    result = subprocess.run([self.config["opencode"] + "/bin/opencode", "debug", "paths", selector],
                                            env=native_env, cwd=root, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), expected_path)
                self.assertFalse(Path(native_env["OPENCODE_DB"]).exists(), "debug paths must not open a database")
                self.assertEqual(len(service["ExecStart"]), 1)
                command = shlex.split(service["ExecStart"][0])
                backend = f"opencode-backend-{project}"
                # The backend starts through direnv so the project devenv
                # reaches shell tools, LSP and formatters.
                self.assertTrue(command[0].endswith("/bin/direnv"), command)
                self.assertEqual(command[1], "exec")
                self.assertEqual(command[2], str(Path(self.config["home"]) / directory))
                self.assertEqual(command[3], wrappers[backend]["path"] + "/bin/" + backend)
                absent = run(backend, command[4:], service["Environment"])
                self.assertEqual(absent["keys"], {}, "missing sops files must omit keys, not inherit fallback")
                self.assertEqual(absent["db"], native_env["OPENCODE_DB"])
                field = "personal" if project == "homelab" else "work"
                self.assertEqual(absent["gh"], environment["HOME"] + "/.config/gh-" + field)
                self.assertFalse(absent["ambient"])
                self.assertEqual(absent["args"], ["serve", "--hostname", "127.0.0.1", "--port", str(port)])
                self.assertEqual(absent["config"]["model"], provider + "/deepseek-v4.1-flash")
                self.assertEqual(absent["config"].get("small_model"), provider + "/deepseek-v4.1-flash")
                self.assertEqual(absent["config"]["default_agent"], "pilot-l1")
                self.assertEqual(sorted(absent["config"]["agents"]), ["pilot-l1", "pilot-l2", "pilot-l3"])
                self.assertEqual(absent["config"]["agents"]["pilot-l1"]["model"],
                                 provider + "/deepseek-v4.1-flash" + ("#max" if project == "homelab" else ""))
                self.assertEqual(absent["config"]["agents"]["pilot-l2"]["model"],
                                 provider + "/deepseek-v4.1-flash" + ("#high" if project == "homelab" else ""))
                self.assertEqual(absent["l2Model"], absent["config"]["agents"]["pilot-l2"]["model"])
                provider_rules = [rule for rule in absent["config"]["experimental"]["policies"]
                                  if rule["action"] == "provider.use"]
                self.assertEqual(provider_rules, [
                    {"action": "provider.use", "resource": "*", "effect": "deny"},
                    {"action": "provider.use", "resource": provider, "effect": "allow"},
                    {"action": "provider.use", "resource": "opencode-go", "effect": "allow"},
                    {"action": "provider.use", "resource": "openai", "effect": "allow"}])
                self.assertTrue(any("three-level" in plugin for plugin in absent["config"]["plugins"]))
                self.assertEqual(absent["projectDisabled"], "1")
                self.assertEqual(absent["configDir"], self.config["configHome"].replace(self.config["home"], environment["HOME"]) + "/opencode")
                self.assertTrue(absent["password"])
                auth_file = Path(environment["HOME"]) / ".local/state/opencode-v2-backends" / project / "server-password"
                self.assertEqual(auth_file.stat().st_mode & 0o777, 0o600)
                before = auth_file.read_bytes()
                (secrets / key_file).write_text("fixture-scoped-key\n")
                present = run(backend, command[1:], service["Environment"])
                self.assertEqual(present["keys"], {key_variable: True})
                self.assertEqual(auth_file.read_bytes(), before, "backend restart must retain client authentication")
                (secrets / key_file).unlink()
                forwarded = run(client, ["--session", "session with spaces", "--model", "custom/model"])
                self.assertEqual(forwarded["args"], ["--auto", "--server", f"http://127.0.0.1:{port}",
                    environment["HOME"] + "/" + directory, "--session", "session with spaces", "--model", "custom/model"])
                self.assertTrue(forwarded["password"])
                repo = Path(environment["HOME"]) / directory
                repo.mkdir(parents=True)
                subprocess.run(["git", "init", "-q", str(repo)], check=True)
                subprocess.run(["git", "-C", str(repo), "-c", "user.email=test@example.invalid",
                                "-c", "user.name=test", "commit", "-q", "--allow-empty", "-m", "init"], check=True)
                worktree = root / f"worktree-{project}"
                subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(worktree)], check=True)
                foreign = root / f"foreign-{project}"
                subprocess.run(["git", "init", "-q", str(foreign)], check=True)
                inside = run(client, cwd=worktree)
                self.assertEqual(inside["args"][3], str(worktree), "same-repository worktree must stay usable")
                outside = run(client, cwd=foreign)
                self.assertEqual(outside["args"][3], str(repo), "foreign checkout must fall back to the project")

    def test_on_demand_clients_wait_for_their_own_authenticated_backend(self):
        expression = '''let
          f = builtins.getFlake (toString ./.);
          inspect = host: let
            base = f.nixosConfigurations.${host};
            current = base.config.home-manager.users.erik;
            h = (base.extendModules {
                modules = [{home-manager.users.erik.homelab.desktopWorkspaces.onDemandBackends = true;}];
              }).config.home-manager.users.erik;
            wanted = home: map (name: home.systemd.user.services."opencode-${name}".Install.WantedBy or [])
              ["homelab" "dataplatform"];
          in {
            defaults = wanted current;
            requested = wanted h;
            systemctl = "${base.pkgs.systemd}/bin/systemctl";
            wrappers = map (p: p.drvPath) (builtins.filter (p: builtins.elem p.name ["ol" "ow"]) h.home.packages);
          };
        in map inspect ["endeavour" "challenger" "kepler"]'''
        desktop, laptop, kepler = json.loads(subprocess.check_output(
            ["nix", "eval", "--json", "--impure", "--expr", expression], cwd=ROOT))
        self.assertEqual(desktop["requested"], [[], []])
        self.assertEqual(desktop, laptop)
        for host in desktop, laptop, kepler:
            self.assertEqual(host["defaults"], [["default.target"]] * 2)
        self.assertEqual(kepler["requested"], kepler["defaults"])
        packages = subprocess.check_output(["nix", "build", "--no-link", "--print-out-paths",
                                            *(drv + "^out" for drv in desktop["wrappers"])], cwd=ROOT, text=True)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            systemctl = root / "systemctl"
            systemctl.write_text("""#!/bin/sh
echo "$*" >> "$HOME/calls"
case "$2" in
  start) exit 0 ;;
  show) echo "$PID" ;;
  *) exit 1 ;;
esac
""")
            systemctl.chmod(0o700)
            received = []

            class Backend(http.server.BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def do_GET(self):
                    auth = self.headers.get("Authorization")
                    received.append((self.path, auth))
                    data = json.dumps({"pid": os.getpid()}).encode() if auth else b""
                    self.send_response(200 if auth else 401)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)

            with http.server.HTTPServer(("127.0.0.1", 0), Backend) as server:
                threading.Thread(target=server.serve_forever, daemon=True).start()
                self.addCleanup(server.shutdown)
                for project, client, port in (("homelab", "ol", 4096), ("dataplatform", "ow", 4097)):
                    script = next(Path(p) / "bin" / client for p in packages.splitlines()
                                  if (Path(p) / "bin" / client).is_file()).read_text()
                    self.assertIn(desktop["systemctl"], script)
                    script = script.replace(desktop["systemctl"], str(systemctl))
                    script = script.replace(self.config["home"], temporary)
                    script = script.replace(f"port = {port}", f"port = {server.server_port}")
                    script = script.replace(f":{port}", f":{server.server_port}")
                    script = script.replace(self.config["opencodeWrapper"] + "/bin/opencode", "echo")
                    password = root / ".local/state/opencode-v2-backends" / project / "server-password"
                    password.parent.mkdir(parents=True)
                    password.write_text("fixture")
                    env = {"PATH": os.environ["PATH"], "HOME": temporary, "PID": str(os.getpid())}
                    calls = root / "calls"
                    calls.write_text("")
                    offline = root / "Projects/erik/homelab"
                    linked = root / "outside"
                    if not linked.exists():
                        subprocess.run(["git", "init", "-q", str(offline)], check=True)
                        subprocess.run(["git", "-C", offline, "-c", "user.email=test@example.invalid",
                                        "-c", "user.name=test", "commit", "-q", "--allow-empty", "-m", "init"], check=True)
                        subprocess.run(["git", "-C", offline, "worktree", "add", "-q", linked], check=True)
                    nested = linked / "nested"
                    subprocess.run(["git", "init", "-q", nested], check=True)
                    broken = root / "broken"
                    (broken / "sub").mkdir(parents=True, exist_ok=True)
                    (broken / ".git").write_text("gitdir: missing\n")
                    for checkout, extra in ((offline, {}), (linked, {}), (linked, {"GIT_DIR": str(root / "missing")}),
                                            (broken / "sub", {}), (nested, {})):
                        blocked = subprocess.run(["bash", "-c", script], env={**env, **extra}, cwd=checkout,
                                                 capture_output=True)
                        self.assertNotEqual(blocked.returncode, 0)
                        self.assertEqual(calls.read_text(), "")
                    untrusted = subprocess.run(["bash", "-c", script], env={**env, "PID": "1"}, cwd=root,
                                               capture_output=True, text=True, timeout=10)
                    self.assertNotEqual(untrusted.returncode, 0)
                    self.assertIn("Unexpected local OpenCode listener", untrusted.stderr)
                    self.assertEqual(received, [("/api/info", None)], "credentials must not reach another process")
                    received.clear()
                    calls.write_text("")
                    result = subprocess.run(["bash", "-c", script], env=env, cwd=root, capture_output=True,
                                            text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(calls.read_text().splitlines()[0], f"--user start opencode-{project}.service")
                    self.assertIn(f"--server http://127.0.0.1:{server.server_port}", result.stdout)
                    self.assertEqual(received, [("/api/info", None), ("/api/info", "Basic b3BlbmNvZGU6Zml4dHVyZQ==")])
                    received.clear()

    def test_default_layout_and_monitor_rules_are_preserved(self):
        rules = self.config["workspaceRules"]
        self.assertFalse(any(rule.get("layout") == "lua:workspace-grid" for rule in rules))
        self.assertTrue(any(rule["workspace"] == "1" and rule.get("monitor") for rule in rules))
        self.assertNotIn("hl.layout.register(", self.config["lua"])

    def test_sixteen_window_units_attach_kepler_sessions(self):
        """Desktop windows attach remote sessions; local snapshots are retired."""
        units = self.config["units"]
        self.assertTrue(self.config["linger"])
        # sd-switch stops removed units, so the old server survives as a
        # migration unit: keep-old, not started, nothing requires it.
        self.assertIn("desktop-tmux", units, "migration server unit missing")
        self.assertEqual(units["desktop-tmux"]["Unit"]["X-SwitchMethod"], "keep-old")
        self.assertFalse(units["desktop-tmux"].get("Install", {}).get("WantedBy"))
        self.assertFalse([name for name in units if name.startswith("tmux-save")], "local snapshots must be retired")
        self.assertNotIn("tmux-save", self.config["timers"])
        self.assertEqual({n for n in units if n.startswith("desktop-window-")},
                         {f"desktop-window-{n}" for n in SESSIONS})
        for name in SESSIONS:
            frontend = units[f"desktop-window-{name}"]
            self.assertIn("graphical-session.target", frontend["Unit"]["PartOf"])
            self.assertEqual(frontend["Unit"].get("X-SwitchMethod"), "keep-old")
            self.assertEqual(frontend["Service"]["Type"], "exec")
            self.assertEqual(frontend["Service"]["EnvironmentFile"], "-%t/desktop-workspaces.lock")
            self.assertIn("$DESKTOP_WORKSPACE_MODE", str(frontend["Service"]["ExecStart"]))
            self.assertNotIn("Requires", frontend["Unit"])
            self.assertNotIn("After", frontend["Unit"])
            self.assertEqual(frontend["Service"].get("Restart", "no"), "no")
            self.assertNotIn("ExecStartPre", frontend["Service"])
            self.assertIn(f"desktop-workspaces attach {name}", str(frontend["Service"]["ExecStart"]))
            self.assertNotIn("workspace-desktop", str(frontend["Service"]["ExecStart"]))

    def test_remote_targets_ignore_the_local_checkout(self):
        expected = {"dataplatform": "/fast/compute/erik/Documents/nstech/dataplatform",
                    "homelab": "/fast/compute/erik/Documents/erik/homelab"}
        self.assertEqual({p["name"]: p["remoteDirectory"] for p in self.config["projects"]}, expected)
        self.assertEqual({p["name"]: p["remoteDirectory"] for p in self.override_projects}, expected,
                         "overriding the local checkout must not move the remote target")

    def test_preserve_old_herdr_backends_during_transition(self):
        """Removing attachment windows must not remove the live servers."""
        for project in ("dataplatform", "homelab"):
            for kind in ("code", "review"):
                name = f"{project}-{kind}"
                backend = self.config["units"][f"desktop-session-{name}"]
                self.assertEqual(backend["Unit"]["X-SwitchMethod"], "keep-old")
                self.assertFalse(backend["Unit"].get("PartOf"))
                self.assertFalse(backend.get("Install", {}).get("WantedBy"))
                self.assertIn(f"--session {name} server", str(backend["Service"]["ExecStart"]))
                self.assertNotIn(f"desktop-window-{name}", self.config["units"])

    def test_sixteen_class_rules_and_both_recovery_triggers(self):
        rules = self.config["rules"]
        for name, workspace in SESSIONS.items():
            matches = [r for r in rules if name in r.get("match", {}).get("class", "")]
            self.assertEqual(len(matches), 1, f"missing stable class rule for {name}")
            self.assertEqual(matches[0]["workspace"], f"{workspace} silent")
        recovery = [b for b in self.config["binds"] if b.get("_args", [None])[0] == "SUPER + SHIFT + R"]
        self.assertEqual(len(recovery), 1)
        self.assertIn("desktop-workspaces recover", json.dumps(recovery))
        self.assertIn("desktop-workspaces recover", json.dumps(self.config["hooks"]))

    def test_route_shortcuts_and_limit_rollout(self):
        self.assertEqual(len(self.config["keplerShortcuts"]), 1)
        terminal = f'{self.config["ghostty"]}/bin/ghostty +new-window'
        sk = f'{self.config["keplerShortcuts"][0]}/bin/sk'
        self.assertEqual(self.config["terminal"], {"_var": f"{terminal} -e {sk}"})
        remote = [b for b in self.config["binds"] if b.get("_args", [None])[0] == "SUPER + T"]
        self.assertEqual(len(remote), 1)
        self.assertEqual(remote[0]["_args"][1]["expr"], "hl.dsp.exec_cmd(terminal)")
        local = [b for b in self.config["binds"] if b.get("_args", [None])[0] == "SUPER + SHIFT + T"]
        self.assertEqual(len(local), 1)
        self.assertEqual(local[0]["_args"][1]["expr"], f'hl.dsp.exec_cmd("{terminal}")')
        self.assertIn("desktop-workspaces launch nvim", json.dumps(self.config["editor"]))
        self.assertIn("desktop-workspaces launch yazi", json.dumps(self.config["yazi"]))
        users = {str(p.relative_to(ROOT)) for p in (ROOT / "modules").rglob("*.nix")
                 if "m.home.desktop-workspaces" in p.read_text() or "m.nixos.desktop-workspaces" in p.read_text()}
        self.assertEqual(users, {
            "modules/hosts/challenger/default.nix",
            "modules/hosts/endeavour/default.nix",
            "modules/hosts/kepler/devtools.nix",
        })

if __name__ == "__main__":
    unittest.main()
