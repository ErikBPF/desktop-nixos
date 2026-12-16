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


def test_public_refresh_has_no_credentials_and_preserves_offline_evidence(
    tmp_path, monkeypatch
):
    run = runpy.run_path(str(SCRIPT))["observe"]
    revision = "a" * 40
    evidence = json.dumps(
        {"revision": revision, "findings": 0, "matches": 0, "outcome": "partial"}
    )
    monkeypatch.setenv("GH_TOKEN", "fixture")
    with (
        patch("subprocess.run", side_effect=[None, OSError()]) as commands,
        patch(
            "subprocess.check_output",
            side_effect=[revision, evidence, revision, evidence],
        ),
    ):
        assert not run(
            tmp_path,
            tmp_path,
            tmp_path,
            "history",
            ["desktop-nixos", "servarr"],
            refresh=True,
        )
    assert commands.call_count == 2
    fetch = commands.call_args
    assert "https://github.com/ErikBPF/desktop-nixos.git" in fetch.args[0]
    assert "GH_TOKEN" not in fetch.kwargs["env"]
    assert fetch.kwargs["env"]["HOME"] == "/dev/null"
    assert "credential.helper=" in fetch.args[0]
    assert "http.extraHeader=" in fetch.args[0]
    assert fetch.kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
    public = json.loads((tmp_path / "desktop-nixos-history.json").read_text())
    assert public["remote"] == "failed" and public["history"]["matches"] == 0
    private = json.loads((tmp_path / "servarr-history.json").read_text())
    assert private["remote"] == "unknown" and private["outcome"] == "reported"


def test_public_refresh_scans_only_the_fetched_main(tmp_path):
    run = runpy.run_path(str(SCRIPT))["observe"]
    revision = "b" * 40
    evidence = json.dumps(
        {"revision": revision, "findings": 0, "matches": 0, "outcome": "partial"}
    )
    with (
        patch("subprocess.run"),
        patch("subprocess.check_output", side_effect=[revision, evidence]) as commands,
    ):
        assert run(
            tmp_path, tmp_path, tmp_path, "history", ["homelab-iac"], refresh=True
        )
    assert tmp_path / "public" / "history" / "homelab-iac" in commands.call_args.args[0]
    assert (
        json.loads((tmp_path / "homelab-iac-history.json").read_text())["remote"]
        == "fetched"
    )


def test_metrics_are_bounded_and_fail_closed(tmp_path):
    publish = runpy.run_path(str(SCRIPT))["publish"]
    receipt = {
        "outcome": "reported",
        "remote": "unknown",
        "finished": 123,
        "revision": "a" * 40,
        "clamav": {
            "repository": "servarr",
            "mode": "full",
            "outcome": "clean",
            "findings": 0,
            "staged": 3,
            "scanned": 3,
            "definition_age_seconds": 12,
            "revision": "a" * 40,
        },
        "gitleaks": {
            "repository": "servarr",
            "mode": "gitleaks",
            "outcome": "partial",
            "matches": 13,
            "reviewed": 11,
            "staged": 3,
            "excluded": {},
            "revision": "a" * 40,
            "findings": 1,
        },
    }
    path = tmp_path / "servarr-daily.json"
    labels = '{source="daily",repository="servarr"}'

    def export():
        path.write_text(json.dumps(receipt))
        publish(tmp_path, "daily", tmp_path)
        return (tmp_path / "repository_daily.prom").read_text()

    av = receipt.pop("clamav")
    missing = export()
    assert f"healthy{labels} 0\n" in missing
    assert f"unreviewed{labels} 2\n" in missing
    receipt["clamav"] = av
    data = export()
    receipt["clamav"]["repository"] = "desktop-nixos"
    assert f"healthy{labels} 0\n" in export()
    receipt["clamav"]["repository"] = "servarr"
    assert "private" not in data
    assert f"healthy{labels} 1\n" in data
    assert f"unreviewed{labels} 2\n" in data
    assert 'healthy{source="daily",repository="desktop-nixos"} 0\n' in data
    receipt["clamav"].update(outcome="findings", findings=1)
    assert f"malware{labels} 1\n" in export()
    assert f"healthy{labels} 0\n" in export()
    receipt["clamav"].update(outcome="clean", findings=0)
    receipt["gitleaks"]["reviewed"] = "private\nfake_metric 1"
    assert "private" not in export()
    assert f"healthy{labels} 0\n" in export()
    receipt["gitleaks"]["reviewed"] = 11
    receipt["remote"] = "failed"
    assert f"healthy{labels} 0\n" in export()
    receipt.update(remote="fetched", history=receipt["gitleaks"])
    receipt["history"].update(repository="desktop-nixos", mode="history")
    (tmp_path / "desktop-nixos-history.json").write_text(json.dumps(receipt))
    publish(tmp_path, "history", tmp_path)
    history = (tmp_path / "repository_history.prom").read_text()
    assert 'healthy{source="history",repository="desktop-nixos"} 1\n' in history
    assert "malware" not in history
