import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/pr-review"))

import collect  # noqa: E402


class OcrCandidateTest(unittest.TestCase):
    def test_gating_requires_enable_and_repo(self):
        cfg = {"enable": True, "repos": ["ErikBPF/desktop-nixos"]}
        self.assertIsNotNone(collect.ocr_settings({"ocr": cfg}, "ErikBPF/desktop-nixos"))
        self.assertIsNone(collect.ocr_settings({"ocr": cfg}, "ErikBPF/other"))
        self.assertIsNone(collect.ocr_settings({"ocr": {**cfg, "enable": False}}, "ErikBPF/desktop-nixos"))
        self.assertIsNone(collect.ocr_settings({"ocr": {**cfg, "repos": []}}, "ErikBPF/desktop-nixos"))
        self.assertIsNone(collect.ocr_settings(None, "ErikBPF/desktop-nixos"))

    def test_invocation_pins_model_effort_and_json(self):
        argv = collect.ocr_invocation(
            {"binary": "/bin/true", "model": "deepseek-v4.1-flash", "effort": "low", "timeout_minutes": 5},
            Path("/worktree"),
            "base-sha",
            "head-sha",
            Path("/bundle/ocr.json"),
            15,
        )
        self.assertEqual(argv[0], "/bin/true")
        self.assertEqual(argv[argv.index("--timeout") + 1], "15")
        self.assertEqual(argv[argv.index("--model") + 1], "deepseek-v4.1-flash")
        self.assertEqual(argv[argv.index("--effort") + 1], "low")
        self.assertEqual(argv[argv.index("--audience") + 1], "agent")
        self.assertEqual(argv[argv.index("--output") + 1], "/bundle/ocr.json")

    def test_budget_is_the_pass_plus_slack_and_stays_inside_the_run_cap(self):
        cap = collect.OCR_RUN_BUDGET_SECONDS - collect.OCR_HEAD_OVERHEAD_SECONDS
        # A pass gets its own minutes plus two minutes of slack, so the CLI can
        # write its JSON before this wrapper kills it.
        for effort in ("low", "medium", "high"):
            self.assertEqual(
                collect.ocr_budget({"timeout_minutes": 15, "effort": effort}),
                15 * 60 + 120,
            )
        self.assertEqual(collect.ocr_budget({"timeout_minutes": 16}), cap)
        self.assertEqual(
            collect.ocr_budget({"timeout_minutes": 15}, remaining=700),
            700 - collect.OCR_HEAD_OVERHEAD_SECONDS,
        )

    def test_cli_minutes_stay_under_the_wrapper_kill(self):
        # OCR multiplies --timeout by the effort rounds, so the value handed
        # over is the allowance divided by them.
        budget = 15 * 60 + 120
        for effort, rounds in (("low", 1), ("medium", 2), ("high", 3)):
            minutes = collect.ocr_cli_minutes({"effort": effort}, budget)
            self.assertEqual(minutes, (budget - 120) // (60 * rounds))
            self.assertLessEqual(minutes * rounds * 60, budget - 120)
        # A clamp on the wrapper prunes the CLI budget too, not just the kill.
        clamped = 700 - collect.OCR_HEAD_OVERHEAD_SECONDS
        minutes = collect.ocr_cli_minutes({"effort": "low"}, clamped)
        self.assertEqual(minutes, (clamped - 120) // 60)
        self.assertLessEqual(minutes * 60, clamped - 120)
        self.assertGreaterEqual(collect.ocr_cli_minutes({"effort": "high"}, 200), 1)

    def test_run_budget_is_recorded_without_calling_ocr(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory)
            args = SimpleNamespace(
                ocr={"enable": True, "repos": ["a/b"], "binary": "/bin/false"},
                ocr_deadline=0,
            )
            collect.ocr_candidates(args, "a/b", "b", "h", bundle, "unused")
            self.assertEqual(json.loads((bundle / "ocr.json").read_text())["status"], "skipped")

    def test_failure_is_recorded_and_not_raised(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "ocr.json"
            collect.ocr_execute({"binary": "/bin/false", "timeout_minutes": 1}, Path(directory), "b", "h", out, 60)
            self.assertEqual(json.loads(out.read_text())["status"], "error")

    def test_success_output_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "fake-ocr"
            fake.write_text(
                "#!/bin/sh\nout=''\nwhile [ $# -gt 0 ]; do [ \"$1\" = --output ] && out=\"$2\"; shift; done\n"
                "printf '%s' '{\"status\":\"complete\",\"comments\":[]}' > \"$out\"\n"
            )
            fake.chmod(0o755)
            out = Path(directory) / "ocr.json"
            collect.ocr_execute({"binary": str(fake), "timeout_minutes": 1}, Path(directory), "b", "h", out, 60)
            self.assertEqual(json.loads(out.read_text())["status"], "complete")

    def test_interrupted_complete_output_is_marked_partial(self):
        for failure in (1, "timeout"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                out = root / "ocr.json"
                out.write_text(json.dumps({"status": "complete", "comments": [{"path": "x"}]}))
                result = subprocess.CompletedProcess([], 1, "", "interrupted")
                with patch.object(collect.subprocess, "run", return_value=result) as run:
                    if failure == "timeout":
                        run.side_effect = subprocess.TimeoutExpired("ocr", 60)
                    collect.ocr_execute({}, root, "b", "h", out, 60)
                kept = json.loads(out.read_text())
                self.assertEqual(kept["status"], "partial")
                self.assertEqual(kept["comments"], [{"path": "x"}])
                self.assertIn("kept 1 candidate(s)", kept["message"])

    def test_checkout_time_reduces_the_model_budget(self):
        for prepared_at in (1300, 1700):
            with self.subTest(prepared_at=prepared_at), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                bundle = root / "bundle"
                bundle.mkdir()
                worktree = root / "worktree"
                worktree.mkdir()
                clock = [1000]
                args = SimpleNamespace(
                    ocr={"enable": True, "repos": ["a/b"]},
                    ocr_deadline=2000,
                )

                def prepare(*args):
                    clock[0] = prepared_at
                    return root / "cache.git", worktree

                with (
                    patch.object(collect.time, "monotonic", side_effect=lambda: clock[0]),
                    patch.object(collect.time, "time", return_value=1000),
                    patch.object(collect, "ocr_prepare", side_effect=prepare) as checkout,
                    patch.object(collect, "ocr_execute") as execute,
                    patch.object(collect.subprocess, "run"),
                ):
                    collect.ocr_candidates(args, "a/b", "b", "h", bundle, "unused")
                checkout.assert_called_once()
                if prepared_at == 1300:
                    execute.assert_called_once()
                    self.assertLessEqual(execute.call_args.args[-1], 2000 - prepared_at - collect.OCR_HEAD_OVERHEAD_SECONDS)
                else:
                    execute.assert_not_called()
                    result = json.loads((bundle / "ocr.json").read_text())
                    self.assertEqual(result["status"], "error")
                    self.assertIn("budget exhausted", result["message"])

    def test_start_is_logged_before_the_cli_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "ocr.json"
            journal = io.StringIO()

            def run(*args, **kwargs):
                self.assertIn("OCR start", journal.getvalue())
                self.assertIn("head=abc123", journal.getvalue())
                self.assertIn("budget=60s", journal.getvalue())
                out.write_text(json.dumps({"status": "complete", "comments": []}))
                return subprocess.CompletedProcess([], 0, "", "")

            with redirect_stderr(journal), patch.object(collect.subprocess, "run", side_effect=run):
                collect.ocr_execute({}, root, "b", "abc123", out, 60)
            self.assertEqual(json.loads(out.read_text())["status"], "complete")
            self.assertIn("OCR done", journal.getvalue())


if __name__ == "__main__":
    unittest.main()
