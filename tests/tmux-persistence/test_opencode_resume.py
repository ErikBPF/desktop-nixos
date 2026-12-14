"""Contracts for resuming OpenCode panes after a Kepler tmux restore."""
import importlib.util
import io
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "modules/hosts/kepler/_kepler-opencode-resume.py"


class OpenCodeResume(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("kepler_opencode_resume", MODULE_PATH)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def test_exact_title_matches_one_session(self):
        sessions = [
            {"id": "ses_a", "title": "Open PRs across three repos"},
            {"id": "ses_b", "title": "Open PRs across three repos two"},
        ]
        self.assertEqual(
            self.module.match_session("Open PRs across three repos", sessions)["id"],
            "ses_a",
        )

    def test_truncated_title_matches_unique_prefix(self):
        self.assertEqual(
            self.module.strip_ellipsis("Forced cookie on dataplatform-datagov\u2026"),
            "Forced cookie on dataplatform-datagov",
        )
        sessions = [
            {"id": "ses_a", "title": "Forced cookie on dataplatform-datagov-dev"},
            {"id": "ses_b", "title": "Forced cookie on another repo"},
        ]
        self.assertEqual(
            self.module.match_session(
                "Forced cookie on dataplatform-datagov\u2026", sessions
            )["id"],
            "ses_a",
        )
        three_dots = [
            {"id": "ses_c", "title": "Open-source knowledge graph tools now"},
        ]
        self.assertEqual(
            self.module.match_session("Open-source knowledge graph...", three_dots)["id"],
            "ses_c",
        )

    def test_generic_and_shell_titles_do_not_match(self):
        self.assertIsNone(self.module.pane_session_title("OpenCode"))
        self.assertIsNone(self.module.pane_session_title("OC | OpenCode"))
        self.assertIsNone(self.module.pane_session_title("kepler"))
        self.assertEqual(
            self.module.pane_session_title("OC | Persistent tmux and direnv devenv"),
            "Persistent tmux and direnv devenv",
        )

    def test_ambiguous_and_short_prefixes_do_not_match(self):
        ambiguous = [
            {"id": "ses_a", "title": "Forced cookie on dataplatform-datagov-dev"},
            {"id": "ses_b", "title": "Forced cookie on dataplatform-datagov-prd"},
        ]
        self.assertIsNone(
            self.module.match_session("Forced cookie on dataplatform-datago\u2026", ambiguous)
        )
        self.assertIsNone(self.module.match_session("Short\u2026", ambiguous))
        duplicates = [
            {"id": "ses_a", "title": "Same title"},
            {"id": "ses_b", "title": "Same title"},
        ]
        self.assertIsNone(self.module.match_session("Same title", duplicates))

    def test_ellipsized_literal_does_not_beat_stem_match(self):
        sessions = [
            {"id": "ses_literal", "title": "Investigate build..."},
            {"id": "ses_full", "title": "Investigate build failures"},
        ]
        self.assertIsNone(
            self.module.match_session("Investigate build...", sessions)
        )
        only_literal = [{"id": "ses_literal", "title": "Investigate build..."}]
        self.assertEqual(
            self.module.match_session("Investigate build...", only_literal)["id"],
            "ses_literal",
        )

    def test_parse_panes_keeps_session_pane_id_command_title_and_path(self):
        panes = self.module.parse_panes(
            "l2:0.0\t%1\tzsh\tOC | Open PRs across three repos\t/worktrees/homelab\n"
            "w9:1.2\t%2\topencode\tOC | Airflow Spark replication two-pod design\t/worktrees/dataplatform\n"
        )
        self.assertEqual(
            panes[0],
            {
                "target": "l2:0.0",
                "pane_id": "%1",
                "command": "zsh",
                "session": "l2",
                "title": "OC | Open PRs across three repos",
                "path": "/worktrees/homelab",
            },
        )
        self.assertEqual(panes[1]["session"], "w9")

    def test_resume_respawns_only_matching_managed_shell_panes(self):
        listing = "\n".join(
            [
                "l2:0.0\t%1\tzsh\tOC | Open PRs across three repos\t/tmp",
                "l4:0.0\t%2\tzsh\tOpenCode\t/tmp",
                "l5:0.0\t%3\topencode\tOC | Persistent tmux and direnv devenv\t/tmp",
                "l6:0.0\t%4\tsleep\tOC | Open PRs across three repos\t/tmp",
                "l7:0.0\t%5\tzsh\tOC | Open PRs across three repos\t/tmp",
                "l11:0.0\t%6\tzsh\tOC | Open PRs across three repos\t/tmp",
                "logs:0.0\t%7\tzsh\tOC | Open PRs across three repos\t/tmp",
                "work:0.0\t%8\tzsh\tOC | Open PRs across three repos\t/tmp",
                "ol1:0.0\t%9\tzsh\tOC | Open PRs across three repos\t/tmp",
                "w9:0.0\t%10\tzsh\tOC | Forced cookie on dataplatform-datagov\u2026\t/",
            ]
        )
        calls = []

        def run(*arguments):
            calls.append(arguments)
            if arguments[0] == "list-panes":
                return subprocess.CompletedProcess([], 0, listing, "")
            if arguments[0] == "display-message":
                pane_id = arguments[3]
                if pane_id == "%5":
                    return subprocess.CompletedProcess(
                        [], 0, "l7\t0\tzsh\tOC | Changed title\t/tmp\n", ""
                    )
                sessions = {"%1": "l2", "%10": "w9"}
                titles = {
                    "%1": "OC | Open PRs across three repos",
                    "%10": "OC | Forced cookie on dataplatform-datagov\u2026",
                }
                paths = {"%1": "/tmp", "%10": "/"}
                return subprocess.CompletedProcess(
                    [],
                    0,
                    f"{sessions[pane_id]}\t0\tzsh\t{titles[pane_id]}\t{paths[pane_id]}\n",
                    "",
                )
            return subprocess.CompletedProcess([], 0, "", "")

        sessions = {
            "homelab": [{"id": "ses_l", "title": "Open PRs across three repos"}],
            "dataplatform": [
                {"id": "ses_w", "title": "Forced cookie on dataplatform-datagov-dev"}
            ],
        }

        def loader(backend, timeout=None):
            return sessions[backend.key], None, False

        backends = (
            self.module.Backend("homelab", "ol", 4096, "/homelab", "l"),
            self.module.Backend("dataplatform", "ow", 4097, "/dataplatform", "w"),
        )
        resumed = self.module.resume(
            backends=backends, tmux_run=run, session_loader=loader, stream=io.StringIO()
        )
        self.assertEqual(resumed, 2)
        respawns = [call for call in calls if call[0] == "if-shell"]
        targets = [call[3] for call in respawns]
        self.assertEqual(targets, ["%1", "%10"])
        self.assertIn("--session ses_l; exec", respawns[0][5])
        self.assertIn("--session ses_w; exec", respawns[1][5])
        self.assertIn("-c /tmp", respawns[0][5])
        self.assertIn("-c / ", respawns[1][5])

    def test_backend_query_retries_while_the_backend_starts(self):
        listing = "l2:0.0\t%1\tzsh\tOC | Open PRs across three repos\t/tmp"
        attempts = []

        def run(*arguments):
            if arguments[0] == "list-panes":
                return subprocess.CompletedProcess([], 0, listing, "")
            if arguments[0] == "display-message":
                return subprocess.CompletedProcess(
                    [], 0, "l2\t0\tzsh\tOC | Open PRs across three repos\t/tmp\n", ""
                )
            return subprocess.CompletedProcess([], 0, "", "")

        def loader(backend, timeout=None):
            attempts.append(backend.key)
            if len(attempts) < 3:
                return None, "homelab: session list failed: connection refused", False
            return (
                [{"id": "ses_l", "title": "Open PRs across three repos"}],
                None,
                False,
            )

        backends = (self.module.Backend("homelab", "ol", 4096, "/homelab", "l"),)
        resumed = self.module.resume(
            backends=backends,
            tmux_run=run,
            session_loader=loader,
            wait_seconds=5,
            sleep=lambda _: None,
            stream=io.StringIO(),
        )
        self.assertEqual(resumed, 1)
        self.assertEqual(attempts, ["homelab", "homelab", "homelab"])

    def test_saturated_session_list_is_refused(self):
        self.assertIsNone(
            self.module.match_session(
                "Same title",
                [{"id": "ses_a", "title": "Same title"}],
                saturated=True,
            )
        )

    def test_attached_or_changed_pane_is_not_respawned(self):
        listing = "\n".join(
            [
                "l2:0.0\t%1\tzsh\tOC | Target session\t/tmp",
                "l3:0.0\t%2\tzsh\tOC | Target session\t/tmp",
                "l4:0.0\t%3\tzsh\tOC | Target session\t/tmp",
            ]
        )
        calls = []

        def run(*arguments):
            calls.append(arguments)
            if arguments[0] == "list-panes":
                return subprocess.CompletedProcess([], 0, listing, "")
            if arguments[0] == "display-message":
                states = {
                    "%1": "l2\t1\tzsh\tOC | Target session\t/tmp",
                    "%2": "l3\t0\tzsh\tOC | Changed title\t/tmp",
                    "%3": "l4\t0\tzsh\tOC | Target session\t/tmp",
                }
                return subprocess.CompletedProcess([], 0, states[arguments[3]] + "\n", "")
            return subprocess.CompletedProcess([], 0, "", "")

        def loader(backend, timeout=None):
            return [{"id": "ses_target", "title": "Target session"}], None, False

        backends = (self.module.Backend("homelab", "ol", 4096, "/homelab", "l"),)
        resumed = self.module.resume(
            backends=backends, tmux_run=run, session_loader=loader, stream=io.StringIO()
        )
        self.assertEqual(resumed, 1)
        respawns = [call for call in calls if call[0] == "if-shell"]
        self.assertEqual([call[3] for call in respawns], ["%3"])

    def test_pane_moved_to_another_managed_session_is_not_respawned(self):
        listing = "l2:0.0\t%1\tzsh\tOC | Target session\t/tmp"
        calls = []

        def run(*arguments):
            calls.append(arguments)
            if arguments[0] == "list-panes":
                return subprocess.CompletedProcess([], 0, listing, "")
            if arguments[0] == "display-message":
                return subprocess.CompletedProcess(
                    [], 0, "w9\t0\tzsh\tOC | Target session\t/tmp\n", ""
                )
            return subprocess.CompletedProcess([], 0, "", "")

        def loader(backend, timeout=None):
            return [{"id": "ses_target", "title": "Target session"}], None, False

        backends = (self.module.Backend("homelab", "ol", 4096, "/homelab", "l"),)
        resumed = self.module.resume(
            backends=backends, tmux_run=run, session_loader=loader, stream=io.StringIO()
        )
        self.assertEqual(resumed, 0)
        self.assertFalse(any(call[0] == "if-shell" for call in calls))

    def test_slow_backend_does_not_block_healthy_backend(self):
        listing = "\n".join(
            [
                "l2:0.0\t%1\tzsh\tOC | Open PRs across three repos\t/tmp",
                "w9:0.0\t%2\tzsh\tOC | Other session\t/",
            ]
        )
        calls = []

        def run(*arguments):
            calls.append(arguments)
            if arguments[0] == "list-panes":
                return subprocess.CompletedProcess([], 0, listing, "")
            if arguments[0] == "display-message":
                return subprocess.CompletedProcess(
                    [], 0, "w9\t0\tzsh\tOC | Other session\t/\n", ""
                )
            return subprocess.CompletedProcess([], 0, "", "")

        def loader(backend, timeout=None):
            if backend.key == "homelab":
                time.sleep(timeout)
                return None, "homelab: timeout", False
            return [{"id": "ses_w", "title": "Other session"}], None, False

        backends = (
            self.module.Backend("homelab", "ol", 4096, "/homelab", "l"),
            self.module.Backend("dataplatform", "ow", 4097, "/dataplatform", "w"),
        )
        resumed = self.module.resume(
            backends=backends,
            tmux_run=run,
            session_loader=loader,
            wait_seconds=1,
            stream=io.StringIO(),
        )
        self.assertEqual(resumed, 1)
        respawns = [call for call in calls if call[0] == "if-shell"]
        self.assertEqual([call[3] for call in respawns], ["%2"])

    def test_pane_guard_covers_session_attachment_shell_and_title(self):
        condition = self.module.pane_guard()
        for expected in (
            "#{==:#{session_name},#{@opencode_session}}",
            "#{==:#{session_attached},0}",
            "#{==:#{pane_current_command},zsh}",
            "#{==:#{pane_current_command},bash}",
            "#{==:#{pane_current_command},sh}",
            "#{==:#{pane_title},#{@opencode_title}}",
        ):
            self.assertIn(expected, condition)

    @unittest.skipUnless(
        shutil.which("tmux") and shutil.which("bash"),
        "tmux and bash binaries required for the isolated restore test",
    )
    def test_isolated_tmux_respawns_only_the_matching_shell_pane(self):
        with tempfile.TemporaryDirectory(prefix="opencode-resume-") as folder:
            root = Path(folder)
            worktree = root / "worktree"
            backend_root = root / "backend"
            worktree.mkdir()
            backend_root.mkdir()
            marker = root / "launched"
            launcher = root / "fake-launcher"
            launcher.write_text(
                "#!/bin/sh\n"
                f"printf '%s\\n' \"$*\" >> {shlex.quote(str(marker))}\n"
                f"printf '%s\\n' \"$PWD\" >> {shlex.quote(str(marker))}\n"
                "exit 0\n"
            )
            launcher.chmod(0o755)

            environment = {key: value for key, value in os.environ.items() if key != "TMUX"}
            environment["TMUX_TMPDIR"] = folder

            def command(*arguments, check=False):
                return subprocess.run(
                    ["tmux", *arguments], capture_output=True, text=True, check=check
                )

            with patch.dict(os.environ, environment, clear=True):
                command(
                    "new-session", "-d", "-s", "l1", "-c", worktree,
                    "bash", "--noprofile", "--norc",
                    check=True,
                )
                command("select-pane", "-t", "l1:0.0", "-T", "OC | Target session")
                command(
                    "split-window", "-t", "l1:0", "-c", folder,
                    "bash", "--noprofile", "--norc",
                    check=True,
                )
                command("select-pane", "-t", "l1:0.1", "-T", "OpenCode")
                command(
                    "split-window", "-t", "l1:0", "-c", folder, "sleep", "30",
                )
                command("select-pane", "-t", "l1:0.2", "-T", "OC | Target session")
                try:
                    pane_id = command(
                        "display-message", "-p", "-t", "l1:0.0", "#{pane_id}"
                    ).stdout.strip()
                    backends = (
                        self.module.Backend(
                            "homelab", str(launcher), 4096, backend_root, "l"
                        ),
                    )
                    sessions = {
                        "homelab": [{"id": "ses_target", "title": "Target session"}]
                    }

                    def loader(backend, timeout=None):
                        return sessions[backend.key], None, False

                    resumed = self.module.resume(
                        backends=backends,
                        session_loader=loader,
                        stream=io.StringIO(),
                    )
                    self.assertEqual(resumed, 1)
                    for _ in range(100):
                        if marker.exists():
                            break
                        time.sleep(0.05)
                    self.assertEqual(
                        marker.read_text().splitlines(),
                        ["--session ses_target", str(worktree)],
                    )
                    # The launcher exits immediately; the pane must fall back to
                    # an interactive shell instead of disappearing.
                    for _ in range(100):
                        current = command(
                            "display-message", "-p", "-t", pane_id,
                            "#{pane_current_command}",
                        )
                        if (
                            current.returncode == 0
                            and current.stdout.strip() in self.module.SHELL_COMMANDS
                        ):
                            break
                        time.sleep(0.05)
                    self.assertEqual(
                        command("display-message", "-p", "-t", pane_id, "#{pane_id}").returncode,
                        0,
                    )
                    self.assertIn(
                        command(
                            "display-message", "-p", "-t", pane_id,
                            "#{pane_current_command}",
                        ).stdout.strip(),
                        self.module.SHELL_COMMANDS,
                    )
                    self.assertEqual(
                        command(
                            "display-message", "-p", "-t", pane_id,
                            "#{pane_current_path}",
                        ).stdout.strip(),
                        str(worktree),
                    )
                finally:
                    command("kill-server")


if __name__ == "__main__":
    unittest.main()
