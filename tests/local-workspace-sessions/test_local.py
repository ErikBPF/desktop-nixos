"""Explicit desktop fallback, independent of remote and synced project paths."""

import fcntl
import json
import os
import sys
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_workspaces import APP, NativeCommands, PROJECTS, SOURCE


class LocalRecovery(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="local desktop ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.lock = self.root / "desktop-workspaces.lock"
        self.enterContext(patch.dict(os.environ, clear=True, PATH=os.environ["PATH"], HOME=str(self.root),
                                     XDG_RUNTIME_DIR=str(self.root), WAYLAND_DISPLAY="wayland-test",
                                     GIT_CONFIG_NOSYSTEM="1"))
        self.config = {"projects": []}
        for name, (prefix, workspace, workspaces) in PROJECTS.items():
            checkout = self.root / "Projects" / ("erik" if name == "homelab" else "nstech") / name
            subprocess.run(["git", "init", "-q", str(checkout)], check=True)
            subprocess.run(["git", "-C", checkout, "-c", "user.email=test@example.invalid",
                            "-c", "user.name=test", "commit", "-q", "--allow-empty", "-m", "fixture"], check=True)
            self.config["projects"].append(dict(
                name=name, directory=str(self.root / "Documents" / name),
                remoteDirectory="/compute/" + name, localDirectory=str(checkout),
                workspaces=workspaces, workspace=workspace, prefix=prefix, count=8))
        self.native = NativeCommands()
        self.starts = {}

        def run(*args):
            if args[:3] == ("systemctl", "--user", "start"):
                if args[3] == "desktop-local-tmux.service":
                    return
                for unit in args[3:]:
                    if unit.startswith("desktop-window-"):
                        self.starts.setdefault(unit, self.lock.read_text())
            return self.native.run(args)

        self.enterContext(patch.object(APP, "run", side_effect=run))

    def test_local_recovery_preserves_running_windows_and_retry_is_remote(self):
        self.native.clients.append(dict(address="0xmoved", workspace={"id": 9},
                                        **{"class": "com.pastelariadev.w1"}))
        self.starts["desktop-window-w1.service"] = ""
        APP.recover(self.config, local=True)
        self.assertEqual(len(self.native.clients), 16)
        self.assertEqual(self.starts["desktop-window-w1.service"], "")
        self.assertEqual(len([v for v in self.starts.values() if "local" in v]), 15)
        self.assertEqual(self.lock.read_text(), "")
        self.starts.clear()
        self.lock.write_text("DESKTOP_WORKSPACE_MODE=local\n")
        APP.recover(self.config)
        self.assertEqual(len(self.native.clients), 16)
        self.assertTrue(all(value == "" for value in self.starts.values()))

    def test_rejects_missing_or_synced_checkout_without_blocking_remote(self):
        path = Path(self.config["projects"][0]["localDirectory"])
        path.rename(self.root / "Documents")
        with self.assertRaisesRegex(ValueError, str(path)):
            APP.recover(self.config, local=True)
        self.assertFalse(path.exists())
        path.symlink_to(self.root / "Documents")
        with self.assertRaisesRegex(ValueError, str(path)):
            APP.recover(self.config, local=True)
        self.assertEqual(self.starts, {})
        APP.recover(self.config)
        self.assertEqual(len(self.native.clients), 16)

    def test_local_session_uses_its_own_socket_and_keeps_remote_aliases(self):
        with patch.object(APP.os, "execvp") as execute:
            APP.attach(self.config, "w1", local=True)
            args = execute.call_args.args[1]
            self.assertEqual(args[0], "tmux")
            self.assertIn("-N", args)
            self.assertIn(str(self.root / "desktop-local.sock"), args)
            self.assertEqual(args[-5:], ["-A", "-s", "w1", "-c", self.config["projects"][0]["localDirectory"]])
            APP.attach(self.config, "w1")
            self.assertEqual(execute.call_args.args[1][:3], ["ssh", "-t", "kepler"])

    def test_shortcut_reports_incomplete_checkout(self):
        path = self.root / "missing"
        self.config["projects"][0]["localDirectory"] = str(path)
        manifest = self.root / "projects.json"
        manifest.write_text(json.dumps(self.config))
        notify = self.root / "notify-send"
        notify.write_text('#!/bin/sh\necho "$@"\n')
        notify.chmod(0o700)
        result = subprocess.run([sys.executable, SOURCE, manifest, "recover-local"],
                                env=dict(os.environ, PATH=str(self.root)),
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(path), result.stderr)
        self.assertIn(str(path), result.stdout)

    def test_local_request_reports_competing_recovery(self):
        with self.lock.open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with self.assertRaisesRegex(RuntimeError, "in progress"):
                APP.recover(self.config, local=True)
        self.assertFalse(self.starts)

    def test_failed_start_clears_local_mode(self):
        self.native.hide_windows = True
        with patch.object(APP, "wait_for_window", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            APP.recover(self.config, local=True)
        self.assertEqual(self.lock.read_text(), "")


class LocalPreparation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="fallback preparation ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = {"HOME": tmp.name, "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
        self.sources = [self.home / "Documents" / p for p in ("nstech/dataplatform", "erik/homelab")]
        self.targets = [self.home / "Projects" / p.relative_to(self.home / "Documents") for p in self.sources]
        self.manifest = self.home / "manifest"
        self.manifest.write_text(json.dumps({"projects": [
            dict(directory=str(source), localDirectory=str(target))
            for source, target in zip(self.sources, self.targets)
        ]}))
        for source in self.sources:
            self.git("init", "-q", "-b", "sample", str(source))
            (source / "file").write_text("committed")
            self.git("-C", source, "add", "file")
            self.git("-C", source, "-c", "user.email=test@example.invalid", "-c", "user.name=test",
                     "commit", "-qm", "fixture")
            self.git("-C", source, "remote", "add", "origin", "https://example.invalid/source")

    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True, env=self.env).strip()

    def command(self, mode, success):
        result = subprocess.run([sys.executable, SOURCE, self.manifest, mode], cwd=self.home,
                                env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        return result.stdout + result.stderr

    def test_prepare_seeds_only_committed_state_and_preserves_existing_work(self):
        missing = self.command("check-local", False)
        for target in self.targets:
            self.assertIn(str(target), missing)
            self.assertFalse(target.exists())
        (self.sources[0] / "file").write_text("in progress")
        (self.sources[0] / "private").write_text("untracked")
        self.git("-C", self.sources[1], "checkout", "--detach", "-q")
        output = self.command("prepare-local", True)
        self.assertIn("uncommitted", output)
        self.assertNotIn("private", output)
        self.assertEqual((self.sources[0] / "file").read_text(), "in progress")
        self.assertFalse((self.targets[0] / "private").exists())
        status = self.command("check-local", True)
        self.assertIn("sample", status)
        self.assertIn("detached", status)
        self.assertEqual(status.count("clean"), 2)
        for source, target in zip(self.sources, self.targets):
            self.assertIn(self.git("-C", source, "rev-parse", "HEAD")[:8], status)
            self.assertEqual((target / "file").read_text(), "committed")
            self.assertEqual(self.git("-C", target, "remote"), "")
            self.git("-C", target, "fsck", "--connectivity-only")
            self.assertFalse((target / ".git/objects/info/alternates").exists())
        (self.targets[0] / "file").write_text("local edits")
        self.sources[0].rename(self.home / "unavailable")
        self.assertIn("dirty", self.command("prepare-local", True))
        self.assertEqual((self.targets[0] / "file").read_text(), "local edits")

    def test_untracked_work_is_reported_even_when_hidden_by_git_config(self):
        source, target = self.sources[0], self.targets[0]
        self.git("-C", source, "config", "status.showUntrackedFiles", "no")
        (source / "draft").write_text("not committed")
        output = self.command("prepare-local", True)
        self.assertFalse((target / "draft").exists())
        self.git("-C", target, "config", "status.showUntrackedFiles", "no")
        (target / "draft").write_text("local work")
        with self.subTest("source"):
            self.assertIn("uncommitted", output)
        with self.subTest("target"):
            self.assertIn("dirty", self.command("check-local", True))

    def test_prepare_refuses_empty_directory_and_symlinked_parent(self):
        first, second = self.targets
        first.mkdir(parents=True)
        second.parent.symlink_to(self.home / "missing")
        output = self.command("prepare-local", False)
        self.assertIn(str(first), output)
        self.assertIn(str(second), output)
        self.assertEqual(list(first.iterdir()), [])
        self.assertFalse((self.home / "missing").exists())

    def test_missing_source_and_borrowed_git_objects_fail(self):
        (self.sources[0] / ".git").rename(self.home / "moved")
        self.git("clone", "-q", "--shared", self.sources[1], self.targets[1])
        output = self.command("prepare-local", False)
        self.assertIn(str(self.sources[0]), output)
        self.assertIn(str(self.targets[1]), output)
        self.assertFalse(self.targets[0].exists())

    def test_broken_target_and_symlinked_source_are_never_followed(self):
        target = self.targets[0]
        target.parent.mkdir(parents=True)
        missing = self.home / "missing"
        target.symlink_to(missing)
        source = self.sources[1]
        source.rename(self.home / "other")
        source.symlink_to(self.home / "other")
        output = self.command("prepare-local", False)
        self.assertIn(str(target), output)
        self.assertIn(str(source), output)
        self.assertEqual(target.readlink(), missing)
        self.assertFalse(missing.exists())
        self.assertFalse(self.targets[1].exists())

    def test_preparation_ignores_git_overrides_and_checks_do_not_run_fsmonitor(self):
        self.env.update(GIT_DIR=str(self.home / "invalid"), GIT_WORK_TREE=str(self.home))
        self.command("prepare-local", True)
        del self.env["GIT_DIR"], self.env["GIT_WORK_TREE"]
        target = self.targets[0]
        monitor = self.home / "monitor"
        monitor.write_text("#!/bin/sh\ntouch monitor-ran\n")
        monitor.chmod(0o700)
        self.git("-C", target, "config", "core.fsmonitor", f"'{monitor}'")
        self.command("check-local", True)
        self.assertFalse((target / "monitor-ran").exists())

    def test_failed_publication_leaves_no_reservation_and_retry_succeeds(self):
        target = self.targets[0]
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(APP, "publish_checkout", side_effect=OSError("publication interrupted")):
            with self.assertRaisesRegex(OSError, "publication interrupted"):
                APP.seed_checkout(self.sources[0], target)
        self.assertFalse(target.exists())
        self.command("prepare-local", True)
        self.assertEqual((target / "file").read_text(), "committed")

    def test_publication_never_replaces_a_racing_empty_directory(self):
        target = self.targets[0]
        target.mkdir(parents=True)
        staged = target.parent / "staged"
        staged.mkdir()
        with self.assertRaises(FileExistsError):
            APP.publish_checkout(staged, target)
        self.assertTrue(staged.is_dir())
        self.assertEqual(list(target.iterdir()), [])
