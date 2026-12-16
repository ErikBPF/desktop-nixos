"""Synthetic Discovery aggregates only. No root access, network or live files."""

import json
import runpy
import tempfile
from pathlib import Path

metrics = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts/discovery-metrics.py")
)
audit = {
    "responses": 8,
    "denied": 0,
    "errors": 0,
    "policy_changes": 0,
    "window_end_seconds": 123,
    "approle_issuance": {
        "successful_responses": 1,
        "without_estimate": 1,
        "earliest_review_seconds": None,
    },
}
robot = {"expiry": "later", "collection": "fresh", "renewal": "unknown"}
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    bao = root / "openbao-audit-observation/latest.json"
    harbor = root / "harbor-expiry-observation/latest.json"
    for path in (bao, harbor):
        path.parent.mkdir(mode=0o700)
        path.touch(mode=0o600)

    def render():
        return metrics["render"](root)

    assert render().count("_healthy{source=") == 2
    bao.write_text(json.dumps(audit))
    harbor.write_text(json.dumps({"harbor": [robot, dict(robot, expiry="never")]}))
    output = render()
    assert '_healthy{source="openbao"} 1' in output
    assert '_timestamp_seconds{source="openbao"} 123' in output
    assert '_events{source="openbao",kind="issuance"} 1' in output
    assert '_healthy{source="harbor"} 1' in output
    assert '_robots{source="harbor",expiry="never"} 1' in output
    target = root / "discovery.prom"
    target.symlink_to(bao)
    root.chmod(0o777)
    try:
        metrics["publish"](target, output)
    except ValueError:
        pass
    else:
        raise AssertionError("unsafe directory accepted")
    root.chmod(0o755)
    metrics["publish"](target, output)
    assert not target.is_symlink() and target.read_text() == output
    assert target.stat().st_mode & 0o777 == 0o644
    assert render() == output

    for change in (
        {"errors": 1, "denied": 1},
        {"policy_changes": 2},
        {"errors": False},
        {"responses": 0},
        {"approle_issuance": {}},
        {"errors": 1},
    ):
        bao.write_text(json.dumps(dict(audit, **change)))
        assert '_healthy{source="openbao"} 0' in render()
    quiet = dict(
        audit,
        responses=0,
        denied=None,
        policy_changes=None,
        errors=None,
        approle_issuance=dict.fromkeys(audit["approle_issuance"]),
    )
    bao.write_text(json.dumps(quiet))
    assert '_healthy{source="openbao"} 1' in render() and "_events{" not in render()
    for change in (
        {"expiry": "expired"},
        {"expiry": "due"},
        {"expiry": "unknown"},
        {"expiry": "private"},
        {"collection": "missing"},
        {"renewal": "failed"},
    ):
        harbor.write_text(json.dumps({"harbor": [robot, dict(robot, **change)]}))
        assert '_healthy{source="harbor"} 0' in render() and "private" not in render()
    harbor.unlink()
    assert '_healthy{source="harbor"} 0' in render()
    original = bao.rename(root / "other")
    bao.symlink_to(original)
    assert '_healthy{source="openbao"} 0' in render()
    print(output, end="")
