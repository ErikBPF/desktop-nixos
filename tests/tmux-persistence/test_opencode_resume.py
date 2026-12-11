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

    def test_parse_panes_keeps_session_target_command_and_title(self):
        panes = self.module.parse_panes(
            "l2:0.0\tzsh\tOC | Open PRs across three repos\n"
            "w9:1.2\topencode\tOC | Airflow Spark replication two-pod design\n"
        )
        self.assertEqual(
            panes[0],
            {
                "target": "l2:0.0",
                "command": "zsh",
                "session": "l2",
                "title": "OC | Open PRs across three repos",
            },
        )
        self.assertEqual(panes[1]["session"], "w9")

    def test_resume_respawns_only_matching_shell_panes(self):
        listing = "\n".join(
            [
                "l2:0.0\tzsh\tOC | Open PRs across three repos",
                "l4:0.0\tzsh\tOpenCode",
                "l5:0.0\topencode\tOC | Persistent tmux and direnv devenv",
                "l6:0.0\tsleep\tOC | Open PRs across three repos",
                "ol1:0.0\tzsh\tOC | Open PRs across three repos",
                "w9:0.0\tzsh\tOC | Forced cookie on dataplatform-datagov\u2026",
            ]
        )
        calls = []

        def run(*arguments):
            calls.append(arguments)
            if arguments[0] == "list-panes":
                return subprocess.CompletedProcess([], 0, listing, "")
            return subprocess.CompletedProcess([], 0, "", "")

        sessions = {
            "homelab": [{"id": "ses_l", "title": "Open PRs across three repos"}],
            "dataplatform": [
                {"id": "ses_w", "title": "Forced cookie on dataplatform-datagov-dev"}
            ],
        }

        def loader(backend):
            return sessions[backend.key], None

        backends = (
            self.module.Backend("homelab", "ol", 4096, "/homelab", "l"),
            self.module.Backend("dataplatform", "ow", 4097, "/dataplatform", "w"),
        )
        resumed = self.module.resume(
            backends=backends, tmux_run=run, session_loader=loader, stream=io.StringIO()
        )
        self.assertEqual(resumed, 2)
        respawns = [call for call in calls if call[0] == "respawn-pane"]
        targets = [call[3] for call in respawns]
        self.assertEqual(targets, ["l2:0.0", "w9:0.0"])
        self.assertEqual(respawns[0][-1], "ol --session ses_l")
        self.assertEqual(respawns[1][-1], "ow --session ses_w")

    def test_backend_query_retries_while_the_backend_starts(self):
        listing = "l2:0.0\tzsh\tOC | Open PRs across three repos"
        attempts = []

        def run(*arguments):
            if arguments[0] == "list-panes":
                return subprocess.CompletedProcess([], 0, listing, "")
            return subprocess.CompletedProcess([], 0, "", "")

        def loader(backend):
            attempts.append(backend.key)
            if len(attempts) < 3:
                return None, "homelab: session list failed: connection refused"
            return (
                [{"id": "ses_l", "title": "Open PRs across three repos"}],
                None,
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

    @unittest.skipUnless(
        shutil.which("tmux") and shutil.which("bash"),
        "tmux and bash binaries required for the isolated restore test",
    )
    def test_isolated_tmux_respawns_only_the_matching_shell_pane(self):
        with tempfile.TemporaryDirectory(prefix="opencode-resume-") as folder:
            root = Path(folder)
            marker = root / "launched"
            launcher = root / "fake-launcher"
            launcher.write_text(
                "#!/bin/sh\n"
                f"printf '%s\\n' \"$*\" >> {shlex.quote(str(marker))}\n"
                "exec sleep 30\n"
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
                    "new-session", "-d", "-s", "l1", "-c", folder,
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
                    backends = (
                        self.module.Backend("homelab", str(launcher), 4096, folder, "l"),
                    )
                    sessions = {
                        "homelab": [{"id": "ses_target", "title": "Target session"}]
                    }

                    def loader(backend):
                        return sessions[backend.key], None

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
                    self.assertEqual(marker.read_text().splitlines(), ["--session ses_target"])
                    for _ in range(100):
                        current = command(
                            "display-message", "-p", "-t", "l1:0.0",
                            "#{pane_current_command}",
                        ).stdout.strip()
                        if current not in self.module.SHELL_COMMANDS:
                            break
                        time.sleep(0.05)
                    # The respawned pane is no longer a shell, so a second pass is a no-op.
                    self.assertEqual(
                        self.module.resume(
                            backends=backends,
                            session_loader=loader,
                            stream=io.StringIO(),
                        ),
                        0,
                    )
                    self.assertEqual(marker.read_text().splitlines(), ["--session ses_target"])
                finally:
                    command("kill-server")


if __name__ == "__main__":
    unittest.main()
