"""Synthetic, disjoint audit segments. No live audit access."""

import json
import subprocess
import sys
from pathlib import Path

script = Path(__file__).resolve().parents[1] / "scripts/audit-observation.py"


def report(data, valid=True):
    result = subprocess.run(
        [sys.executable, script],
        check=False,
        input=json.dumps(data),
        text=True,
        capture_output=True,
    )
    assert "private" not in result.stdout + result.stderr
    if not valid:
        assert result.returncode != 0
        return
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


segments = [["denied", "policy_change"], ["denied", "other"]]
r = report({"segments": segments, "delivery_gap": True})
assert r["denied"] == 2, r
assert r["policy_changes"] == 1 and r["delivery_gap"] is True
assert r["lost"] is None and r["missing_watch_keys"] is None
keys = [
    "auth_config",
    "shadow_changes",
    "passwd_changes",
    "group_changes",
    "sudoers_changes",
    "sudo_log",
]
r = report({"watch_keys": keys[:-1], "lost": 3})
assert r["missing_watch_keys"] == ["sudo_log"] and r["lost"] == 3
assert r["denied"] is None and r["delivery_gap"] is None
r = report({"segments": [["other"]], "watch_keys": keys, "lost": 0})
assert r["missing_watch_keys"] == [] and r["denied"] == 0
assert report({"segments": [[]]})["denied"] is None
for bad in [
    {"segments": [["private"]]},
    {"lost": -1},
    {"lost": True},
    {"raw": "private"},
    {"watch_keys": "private"},
    {"delivery_gap": 1},
]:
    report(bad, False)
