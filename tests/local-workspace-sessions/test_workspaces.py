"""Behavior bindings for desktop windows attached to Kepler tmux sessions."""
import importlib.util
import fcntl
import json
import os
import shlex
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[2] / "modules/desktop/_workspace-sessions.py"
SPEC = importlib.util.spec_from_file_location("workspace_sessions", SOURCE)
APP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(APP)
PROJECTS = {
    "dataplatform": ("w", 2, [2, 3, 4]),
    "homelab": ("l", 7, list(range(5, 13))),
}
SESSION_NAMES = [f"{prefix}{i}" for prefix, _, _ in PROJECTS.values() for i in range(1, 9)]


class NativeCommands:
    def __init__(self):
        self.calls = []
        self.workspace = 1
        self.clients = []
        self.focus = "0xoriginal"
        self.direction = "r"
        self.hide_windows = False
        self.delay_first = False

    def dispatch(self, expression):
        assert expression.startswith("hl.dsp."), "Lua mode requires a dispatcher expression"
        if expression.startswith("hl.dsp.focus({window = "):
            self.focus = json.loads(expression.split(" = ", 1)[1][:-2]).removeprefix("address:")
        elif expression.startswith("hl.dsp.layout("):
            message = json.loads(expression[len("hl.dsp.layout("):-1])
            if message.startswith("preselect "):
                self.direction = message.split()[1]

    def run(self, argv, **kwargs):
        argv = list(argv)
        self.calls.append(argv)
        assert not kwargs.get("shell"), "Commands require argv"
        status, output = 0, ""
        if argv[0] == "hyprctl":
            if argv[-1] == "clients":
                if self.delay_first and self.clients:
                    self.delay_first = False
                    output = "[]"
                else:
                    output = json.dumps(self.clients)
            elif argv[-1] == "activewindow":
                output = json.dumps({"address": self.focus})
            elif argv[1] in ("dispatch", "--batch"):
                commands = argv[2].split(";") if argv[1] == "--batch" else ["dispatch " + argv[2]]
                for command in commands:
                    assert command.strip().startswith("dispatch ")
                    self.dispatch(command.strip().removeprefix("dispatch "))
            else:
                output = json.dumps({"id": self.workspace})
        elif argv[:3] == ["systemctl", "--user", "import-environment"]:
            pass
        elif argv[:3] == ["systemctl", "--user", "start"] and self.hide_windows:
            pass
        elif argv[:3] == ["systemctl", "--user", "start"]:
            for unit in argv[3:]:
                name = unit.removeprefix("desktop-window-").removesuffix(".service")
                cls = "com.pastelariadev." + name
                if any(c["class"] == cls for c in self.clients):
                    continue
                workspace = 2 if name.startswith("w") else 7
                anchor = next((c for c in self.clients if c["address"] == self.focus and c["workspace"]["id"] == workspace), None)
                size = [1920, 1080]
                if anchor:
                    anchor["size"][0 if self.direction == "r" else 1] /= 2
                    size = anchor["size"].copy()
                client = {"class": cls, "address": f"0x{len(self.clients)+1}", "workspace": {"id": workspace}, "size": size, "floating": False}
                self.clients.append(client)
                self.focus = client["address"]
        else:
            pass
        if status and kwargs.get("check"):
            raise subprocess.CalledProcessError(status, argv, stderr="native command failed")
        return subprocess.CompletedProcess(argv, status, output, "native command failed" if status else "")


class WorkspaceBehavior(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = {"remoteHome": "/home/erik", "projects": []}
        for name, (prefix, workspace, workspaces) in PROJECTS.items():
            directory = Path(self.temp.name) / (name + " project")
            directory.mkdir()
            self.config["projects"].append(dict(
                name=name, directory=str(directory), remoteDirectory="/compute/" + name + " project",
                workspaces=workspaces, workspace=workspace, prefix=prefix, count=8))
        self.native = NativeCommands()
        self.addCleanup(patch.stopall)
        patch("subprocess.run", side_effect=lambda *a, **kw: self.native.run(*a, **kw)).start()
        patch("time.sleep").start()

    def test_each_window_session_attaches_the_matching_kepler_session(self):
        for project, name in APP.sessions(self.config):
            with self.subTest(session=name), patch.object(APP.os, "execvp") as execute:
                APP.attach(self.config, name)
            command = execute.call_args.args[1]
            self.assertEqual(command[:3], ["ssh", "-t", "kepler"])
            self.assertIn(f"directory={shlex.quote(project['remoteDirectory'])}", command[3])
            self.assertIn(f"tmux -N new-session -A -s {shlex.quote(name)}", command[3])
            self.assertIn("kepler-tmux-defaults", command[3])
            self.assertIn('-c "$directory"', command[3])

    def test_unknown_session_never_starts_ssh(self):
        with patch.object(APP.os, "execvp") as execute:
            with self.assertRaises(StopIteration):
                APP.attach(self.config, "x1")
        execute.assert_not_called()

    def test_route_terminal_applications_at_workspace_boundaries(self):
        """Route new desktop terminal applications, including Yazi's explicit root."""
        for workspace in [-99, -1, 0, *range(1, 14)]:
            for app in ("shell", "nvim", "yazi"):
                with self.subTest(workspace=workspace, app=app):
                    self.native.workspace = workspace
                    self.native.calls.clear()
                    APP.launch(self.config, app)
                    launches = [call for call in self.native.calls if call[0] == "ghostty"]
                    self.assertEqual(len(launches), 1)
                    launch = launches[0]
                    project = next((item for item in self.config["projects"] if workspace in item["workspaces"]), None)
                    if project:
                        self.assertIn("--working-directory=" + project["directory"], launch)
                        if app == "yazi":
                            self.assertEqual(launch[-3:], ["-e", "yazi", project["directory"]])
                    else:
                        self.assertFalse(any(arg.startswith("--working-directory") for arg in launch))
                        if app == "yazi":
                            self.assertEqual(launch[-2:], ["-e", "yazi-resume"])
                    if app == "nvim":
                        self.assertEqual(launch[-2:], ["-e", "nvim"])
                    if app == "shell":
                        self.assertNotIn("-e", launch)

    def test_remote_picker_follows_same_workspace_boundaries(self):
        self.assertTrue(hasattr(APP, "remote"), "workspace-aware remote route is missing")
        for workspace in [-99, -1, 0, *range(1, 14)]:
            self.native.workspace = workspace
            with self.subTest(workspace=workspace), patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": "test"}), patch.object(APP.os, "execvp") as execute:
                APP.remote(self.config)
                command = execute.call_args.args[1]
                self.assertEqual(command[:3], ["ssh", "-t", "kepler"])
                expected = "/compute/dataplatform project" if 2 <= workspace <= 4 else "/compute/homelab project" if 5 <= workspace <= 12 else "/home/erik"
                self.assertEqual(shlex.split(command[3]), ["tmux-resume", expected])

    def test_remote_without_hyprland_uses_home_and_does_not_probe_desktop(self):
        self.assertTrue(hasattr(APP, "remote"), "workspace-aware remote route is missing")
        with patch.dict(os.environ, {}, clear=True), patch.object(APP.os, "execvp") as execute:
            APP.remote(self.config)
        self.assertEqual(self.native.calls, [])
        self.assertEqual(shlex.split(execute.call_args.args[1][3]), ["tmux-resume", "/home/erik"])

    def test_broken_hyprland_query_does_not_fall_back_or_start_ssh(self):
        with patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": "stale"}), patch.object(APP, "run", side_effect=subprocess.CalledProcessError(1, ["hyprctl"])), patch.object(APP.os, "execvp") as execute:
            with self.assertRaises(subprocess.CalledProcessError):
                APP.remote(self.config)
        execute.assert_not_called()

    def test_existing_workspace_recovery_does_not_rearrange(self):
        self.native.clients = [{"class": "user-window", "address": f"0xu{ws}", "workspace": {"id": ws}, "floating": False, "size": [700, 400]} for ws in (2, 3, 7, 8)]
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-test"}):
            APP.recover(self.config)
            APP.recover(self.config)
        starts = [call for call in self.native.calls if call[:3] == ["systemctl", "--user", "start"]]
        self.assertEqual(len(starts), 2)
        for call in starts:
            self.assertEqual(set(call[3:]), {f"desktop-window-{name}.service" for name in SESSION_NAMES})
        self.assertFalse(any("dispatch" in call for call in self.native.calls))
        self.assertEqual(self.native.calls[0][:3], ["systemctl", "--user", "import-environment"])

    def test_empty_workspaces_use_balanced_native_splits_once(self):
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-test"}):
            APP.recover(self.config)
        for ws, count, dimensions in ((2, 8, [480, 540]), (7, 8, [480, 540])):
            clients = [c for c in self.native.clients if c["workspace"]["id"] == ws]
            self.assertEqual(len(clients), count)
            self.assertTrue(all(c["size"] == dimensions for c in clients), clients)
        self.assertEqual(self.native.focus, "0xoriginal")
        self.assertEqual(len([call for call in self.native.calls if call[:3] == ["systemctl", "--user", "start"]]), 16)
        self.assertLess(len(self.native.calls), 68)
        self.native.calls.clear()
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-test"}):
            APP.recover(self.config)
        self.assertFalse(any("dispatch" in call for call in self.native.calls))

    def test_delayed_window_wakes_on_event_then_checks_actual_clients(self):
        self.native.delay_first = True
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wl", "HYPRLAND_INSTANCE_SIGNATURE": "test",
                                     "XDG_RUNTIME_DIR": self.temp.name}), patch("socket.socket") as sock:
            events = sock.return_value.__enter__.return_value
            events.recv.return_value = b"openwindow>>1,2,com.pastelariadev.w1,w1\n"
            APP.recover(self.config)
            events.recv.assert_called_once()
            APP.time.sleep.assert_not_called()
        self.assertEqual(len(self.native.clients), 16)

    def test_window_socket_disconnect_returns_to_polling(self):
        window = {"address": "0x1", "class": "com.pastelariadev.w1", "workspace": {"id": 2}}
        snapshots = iter([[], [], [window]])
        with patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": "test", "XDG_RUNTIME_DIR": self.temp.name}), \
                patch("socket.socket") as sock:
            events = sock.return_value.__enter__.return_value
            events.recv.return_value = b""
            self.assertEqual(APP.wait_for_window(lambda: next(snapshots), 2, "w1"), ([window], "0x1"))
            events.recv.assert_called_once()
            APP.time.sleep.assert_called_once_with(0.1)

    def test_window_timeout_restores_focus_and_stops_starting(self):
        self.native.hide_windows = True
        patch("time.monotonic", side_effect=range(12)).start()
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-test"}):
            with self.assertRaises(RuntimeError):
                APP.recover(self.config)
        self.assertEqual(self.native.focus, "0xoriginal")
        self.assertEqual(len([call for call in self.native.calls if call[:3] == ["systemctl", "--user", "start"]]), 1)
        self.assertLess(len(self.native.calls), 1000)

    def test_recovery_without_display_does_not_import_entire_environment(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                APP.recover(self.config)
        self.assertEqual(self.native.calls, [])

    def test_concurrent_recovery_does_not_change_focus_or_start_windows(self):
        lock = Path(self.temp.name) / "desktop-workspaces.lock"
        with lock.open("w") as held, patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-test", "XDG_RUNTIME_DIR": self.temp.name}):
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            APP.recover(self.config)
        self.assertEqual(self.native.calls, [])

    def test_moved_project_windows_are_not_rearranged_or_waited_at_old_workspace(self):
        self.native.clients = [{"class": "com.pastelariadev." + name, "address": f"0xm{i}", "workspace": {"id": 9}, "floating": False, "size": [700, 400]} for i, name in enumerate(SESSION_NAMES)]
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-test"}):
            APP.recover(self.config)
        self.assertFalse(any("dispatch" in call for call in self.native.calls))
        self.assertTrue(all(client["workspace"]["id"] == 9 for client in self.native.clients))


class RemoteCommand(unittest.TestCase):
    def run_remote(self, states, server_ready=False, create_directory=True, start_status=0):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        binaries = root / "bin"
        binaries.mkdir()
        state_file = root / "states"
        state_file.write_text("\n".join(states) + "\n")
        server_ready_file = root / "server-ready"
        if server_ready:
            server_ready_file.touch()
        calls = root / "calls"
        calls.touch()
        stubs = {
            "systemctl": f'''#!/bin/sh
echo "systemctl $*" >> {calls}
if [ "$1" = "--user" ]; then
  if [ {start_status} -eq 0 ]; then touch {server_ready_file}; fi
  exit {start_status}
fi
if [ "$1" = "is-active" ]; then
  state=$(head -n1 {state_file})
  tail -n +2 {state_file} > {state_file}.next && mv {state_file}.next {state_file}
  printf '%s\\n' "$state"
  [ "$state" = active ] && exit 0
  exit 3
fi
exit 0
''',
            "tmux": f'''#!/bin/sh
echo "tmux $*" >> {calls}
if [ "$1" = "-N" ] && [ "$2" = "list-sessions" ]; then
  [ -f {server_ready_file} ] && exit 0
  exit 1
fi
exit 0
''',
            "sleep": "#!/bin/sh\nexit 0\n",
        }
        for name, text in stubs.items():
            path = binaries / name
            path.write_text(text)
            path.chmod(0o700)
        project = dict(name="work", remoteDirectory=str(root / "project"))
        if create_directory:
            (root / "project").mkdir()
        environment = {**os.environ, "PATH": str(binaries) + os.pathsep + os.environ["PATH"]}
        result = subprocess.run(["sh", "-c", APP.remote_command(project, "w1")],
                                env=environment, capture_output=True, text=True)
        return result, calls.read_text().splitlines()

    def test_waits_through_queued_and_activating_defaults(self):
        result, calls = self.run_remote(["inactive", "activating", "active"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0], "systemctl is-active kepler-tmux-defaults")
        self.assertEqual(calls.count("systemctl is-active kepler-tmux-defaults"), 3)
        self.assertIn("systemctl --user start kepler-tmux.service", calls)
        self.assertTrue(calls[-1].startswith("tmux -N new-session -A -s w1 -c "), calls[-1])

    def test_failed_defaults_fail_promptly_without_starting_a_server(self):
        result, calls = self.run_remote(["failed"])
        self.assertEqual(result.returncode, 1)
        self.assertIn("Kepler tmux defaults are not ready: failed", result.stderr)
        self.assertNotIn("systemctl --user start kepler-tmux.service", calls)
        self.assertFalse(any(call.startswith("tmux") for call in calls))

    def test_refuses_a_missing_project_directory_after_defaults_are_active(self):
        result, calls = self.run_remote(["active"], create_directory=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Kepler project directory is unavailable", result.stderr)
        self.assertEqual([call for call in calls if call.startswith("tmux")], [])

    def test_ready_server_still_starts_managed_service_before_attach(self):
        result, calls = self.run_remote(["active"], server_ready=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("systemctl --user start kepler-tmux.service", calls)
        start = calls.index("systemctl --user start kepler-tmux.service")
        attach = next(i for i, call in enumerate(calls) if call.startswith("tmux -N new-session -A -s w1"))
        self.assertLess(start, attach)

    def test_failed_managed_start_exits_before_attach(self):
        result, calls = self.run_remote(["active"], start_status=1)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Kepler tmux server did not start", result.stderr)
        self.assertFalse(any(call.startswith("tmux -N new-session") for call in calls))


if __name__ == "__main__":
    unittest.main()
