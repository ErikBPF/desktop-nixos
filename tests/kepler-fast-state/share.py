"""Run inside a disposable user and mount namespace."""
import runpy
import subprocess
import tempfile
from pathlib import Path

storage = runpy.run_path(str(Path(__file__).parents[2] / "modules/hosts/kepler/_storage.py"))
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    base = root / "snapshots"
    export = root / "export"
    export.mkdir()
    storage["prepare"](base, "cp-1", True, export)
    base.rename(root / "original")
    (base / "cp-1").mkdir(parents=True)
    assert export.samefile(root / "original/cp-1")
    assert not export.samefile(base / "cp-1")
    (export / "probe").touch()
    assert (root / "original/cp-1/probe").exists()
    assert not (base / "cp-1/probe").exists()
    subprocess.run(["umount", export], check=True)
print("Snapshot export pinned across path replacement")
