"""Run inside a disposable user and mount namespace."""
import os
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
    fd = os.open(root, os.O_DIRECTORY)
    identity = storage["mount_id"](fd)
    dev = os.fstat(fd).st_dev
    os.close(fd)
    rows = [f"{identity} 2 {os.major(dev)}:{os.minor(dev)} / {root} rw - zfs bulk-pool/data rw"]
    base.mkdir(mode=0o700)
    (base / "cp-1").mkdir(mode=0o700)
    storage["prepare"](base, "cp-1", rows, export, base_inode=base.stat().st_ino)
    base.rename(root / "original")
    (base / "cp-1").mkdir(parents=True)
    assert export.samefile(root / "original/cp-1")
    assert not export.samefile(base / "cp-1")
    (export / "probe").touch()
    assert (root / "original/cp-1/probe").exists()
    assert not (base / "cp-1/probe").exists()
    subprocess.run(["umount", export], check=True)
print("Snapshot export pinned across path replacement")
