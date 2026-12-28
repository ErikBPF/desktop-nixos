import os
import runpy
from pathlib import Path

import pytest


@pytest.fixture
def storage():
    script = Path(__file__).parents[2] / "modules/hosts/kepler/_storage.py"
    assert script.exists(), "Kepler storage collector missing"
    return runpy.run_path(str(script))


def test_snapshot_roots(storage, tmp_path):
    base = tmp_path / "snapshots"
    prepare = storage["prepare"]
    with pytest.raises(RuntimeError):
        prepare(base, "cp-1", False)
    assert not base.exists()
    prepare(base, "cp-1", True)
    share = base / "cp-1"
    prepare(base, "cp-1", True)
    assert share.stat().st_mode & 0o777 == 0o700
    snapshot = share / "etcd-snapshot-cp-1-123"
    snapshot.touch()
    check = storage["snapshot"]
    assert check(share, [share]) == (1, 0)
    snapshot.write_bytes(b"test")
    assert check(share, [tmp_path]) == (0, 0)
    # Copying an old snapshot must not reset the recovery clock.
    for name in ("456.partial", "9999999999", "backup"):
        (share / f"etcd-snapshot-cp-1-{name}").write_bytes(b"ignored")
    assert check(share, [tmp_path, share]) == (1, 123)
    (base / "cp-2").symlink_to(tmp_path)
    with pytest.raises(OSError):
        prepare(base, "cp-2", True)


def test_smart(storage):
    data = {"ata_smart_attributes": {"table": [
        {"id": key, "name": name, "raw": {"value": value}}
        for key, name, value in [(231, "SSD_Life_Left", 0), (233, "Flash_Writes_GiB", 42),
                                 (241, "Lifetime_Writes_GiB", 12), (244, "Average_Erase_Count", 700)]
    ]}}
    assert storage["attributes"](data, 32) == {
        "life_left_percent": 0, "nand_written_bytes_total": 42 << 30,
        "host_written_bytes_total": 12 << 30, "average_erase_cycles": 700,
    }
    with pytest.raises(ValueError):
        storage["attributes"](data, 2)
    data["ata_smart_attributes"]["table"].pop()
    with pytest.raises(ValueError):
        storage["attributes"](data, 0)


def test_only_expected_mount(storage, tmp_path):
    device = tmp_path.stat().st_dev
    row = f"1 2 {os.major(device)}:{os.minor(device)} / {tmp_path} rw - zfs bulk-pool/data rw"
    ready = storage["bulk_ready"]
    assert ready(tmp_path, [row])
    assert not ready(tmp_path, [])
    assert not ready(tmp_path, [row.replace("bulk-pool", "fast-pool")])
    assert not ready(tmp_path, [row.replace(" / ", " /subdir ")])


def test_replaced_share_cannot_refresh_export(storage, tmp_path, monkeypatch):
    base = tmp_path / "snapshots"
    share = base / "cp-1"
    share.mkdir(parents=True)
    (share / "etcd-snapshot-cp-1-123").write_bytes(b"old")
    root = Path(f"/proc/{os.getpid()}/root") / share.relative_to("/")
    original_stat = Path.stat

    def replace_after_stat(path, *args, **kwargs):
        info = original_stat(path, *args, **kwargs)
        if path == share and kwargs.get("follow_symlinks", True):
            base.rename(tmp_path / "original")
            share.mkdir(parents=True)
            (share / "etcd-snapshot-cp-1-456").write_bytes(b"new")
        return info

    monkeypatch.setattr(Path, "stat", replace_after_stat)
    assert storage["snapshot"](share, [root]) == (1, 123)
    assert (tmp_path / "original").exists()
