"""Check the evaluated Kepler default and local report with synthetic evidence."""

import json
import runpy
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
stable = "/run/current-system/sw/libexec/podman/catatonit"
actual = subprocess.check_output(
    [
        "nix",
        "eval",
        "--offline",
        "--no-write-lock-file",
        "--raw",
        ".#nixosConfigurations.kepler.config.virtualisation.containers.containersConf.settings.containers.init_path",
    ],
    cwd=root,
    text=True,
)
assert actual == stable
script = root / "scripts/sync-observation.py"
observer = runpy.run_path(str(script))
assert observer["STABLE"] == actual
state = observer["sync_state"]
assert state("active", "exited", "success", 457) == "ok"
assert state("activating", "auto-restart", "exit-code", 1) == "retrying"
assert state("activating", "auto-restart", "exit-code", 457) == "restart-loop"
assert state("failed", "failed", "exit-code", 0) == "failed"
assert state("inactive", "dead", "success", 0) == "unknown"

with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    cid = "a" * 64
    path = base / cid / "userdata/config.json"
    path.parent.mkdir(parents=True)
    classify = observer["init_state"]
    assert classify(base, cid, path) == "unknown"
    for source, expected in [
        (stable, "stable"),
        ("/nix/store/old/libexec/podman/catatonit", "pinned"),
        ("private", "unknown"),
    ]:
        path.write_text(
            json.dumps(
                {"mounts": [{"destination": "/run/podman-init", "source": source}]}
            )
        )
        assert classify(base, cid, path) == expected
        assert classify(base, "b" * 64, path) == "unknown"
    path.write_text("private")
    assert classify(base, cid, path) == "unknown"
    path.rename(base / "private")
    path.symlink_to(base / "private")
    assert classify(base, cid, path) == "unknown"

unit = "ActiveState=active\nSubState=exited\nResult=success\nNRestarts=0\n"
with patch("subprocess.check_output", side_effect=[unit, OSError("private")]):
    evidence = observer["report"]()
    assert evidence["sync"] == "ok" and evidence["init"] is None
    assert "private" not in json.dumps(evidence)
