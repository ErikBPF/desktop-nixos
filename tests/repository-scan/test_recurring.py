"""Exercise scheduling with synthetic scanner results and no user service."""

import json
import runpy
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/repository-observation.py"


def test_failed_target_cannot_hide_peer_or_replace_complete_result(tmp_path):
    run = runpy.run_path(str(SCRIPT))["observe"]
    revision = "a" * 40
    state = tmp_path / "state"
    complete = json.dumps({"outcome": "findings", "revision": revision, "findings": 1})
    partial = json.dumps(
        {"outcome": "partial", "revision": revision, "matches": 1, "findings": 0}
    )
    with patch(
        "subprocess.check_output",
        side_effect=[FileNotFoundError(), revision, complete, partial],
    ):
        assert not run(tmp_path, tmp_path, state, "daily", ["servarr", "desktop-nixos"])
    assert json.loads((state / "servarr-daily.json").read_text())["outcome"] == "error"
    receipt = state / "desktop-nixos-complete.json"
    previous = receipt.read_text()
    assert json.loads(previous)["findings"] == 1
    with patch("subprocess.check_output", side_effect=[revision, partial, partial]):
        assert not run(tmp_path, tmp_path, state, "daily", ["desktop-nixos"])
    assert receipt.read_text() == previous


def test_history_records_partial_without_claiming_completion(tmp_path):
    run = runpy.run_path(str(SCRIPT))["observe"]
    revision = "b" * 40
    partial = json.dumps(
        {"outcome": "partial", "revision": revision, "matches": 1, "findings": 1}
    )
    with patch("subprocess.check_output", side_effect=[revision, partial]) as command:
        assert run(tmp_path, tmp_path, tmp_path, "history", ["servarr"])
        assert "--history" in command.call_args.args[0]
    assert not (tmp_path / "servarr-complete.json").exists()
    assert (
        json.loads((tmp_path / "servarr-history.json").read_text())["history"][
            "outcome"
        ]
        == "partial"
    )


def test_empty_history_is_not_a_successful_run(tmp_path):
    run = runpy.run_path(str(SCRIPT))["observe"]
    rev = "c" * 40
    empty = json.dumps(
        {"revision": rev, "outcome": "partial", "findings": 0, "staged": 0}
    )
    with patch("subprocess.check_output", side_effect=[rev, empty]):
        assert not run(tmp_path, tmp_path, tmp_path, "history", ["servarr"])


def test_daily_gitleaks_survives_av_failure(tmp_path):
    run = runpy.run_path(str(SCRIPT))["observe"]
    rev = "d" * 40
    evidence = json.dumps(
        {"revision": rev, "outcome": "partial", "matches": 0, "findings": 0}
    )
    with patch("subprocess.check_output", side_effect=[rev, OSError(), evidence]):
        assert not run(tmp_path, tmp_path, tmp_path, "daily", ["servarr"])
    receipt = json.loads((tmp_path / "servarr-daily.json").read_text())
    assert receipt["gitleaks"]["matches"] == 0


def test_unwritable_receipt_does_not_skip_next_repository(tmp_path):
    run = runpy.run_path(str(SCRIPT))["observe"]
    revision = "a" * 40
    evidence = json.dumps(
        {"revision": revision, "outcome": "partial", "matches": 0, "findings": 0}
    )
    (tmp_path / "servarr-history.tmp").mkdir()
    with patch("subprocess.check_output", side_effect=[revision, evidence] * 2):
        assert not run(
            tmp_path, tmp_path, tmp_path, "history", ["servarr", "homelab-iac"]
        )
    assert (
        json.loads((tmp_path / "homelab-iac-history.json").read_text())["outcome"]
        == "reported"
    )
