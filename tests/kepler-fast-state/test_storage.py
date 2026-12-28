import os
import runpy
from pathlib import Path

import pytest


@pytest.fixture
def storage():
    script = Path(__file__).parents[2] / "modules/hosts/kepler/_storage.py"
    assert script.exists(), "Kepler storage collector missing"
    return runpy.run_path(str(script))


@pytest.fixture
def mount_rows(storage, tmp_path):
    fd = os.open(tmp_path, os.O_DIRECTORY)
    try:
        identity = storage["mount_id"](fd)
        dev = os.fstat(fd).st_dev
        return [f"{identity} 2 {os.major(dev)}:{os.minor(dev)} / {tmp_path} rw - zfs bulk-pool/data rw"]
    finally:
        os.close(fd)


def probe(storage, share, roots, mount_rows):
    base = share.parent
    with storage["verified_node"](base, share.name, mount_rows, base.stat().st_ino) as fd:
        return storage["snapshot"](fd, share.name, roots)


def test_snapshot_roots(storage, tmp_path, mount_rows):
    base = tmp_path / "snapshots"
    prepare = storage["prepare"]
    with pytest.raises(RuntimeError):
        prepare(base, "cp-1", [])
    assert not base.exists()
    base.mkdir(mode=0o700)
    inode = base.stat().st_ino
    share = base / "cp-1"
    with pytest.raises(FileNotFoundError):
        prepare(base, "cp-1", mount_rows, base_inode=inode)
    share.mkdir(mode=0o700)
    prepare(base, "cp-1", mount_rows, base_inode=inode)
    assert share.stat().st_mode & 0o777 == 0o700
    snapshot = share / "etcd-snapshot-cp-1-123"
    snapshot.touch()
    def check(share, roots):
        return probe(storage, share, roots, mount_rows)

    assert check(share, [share]) == (1, 0)
    snapshot.write_bytes(b"test")
    assert check(share, [tmp_path]) == (0, 0)
    # Copying an old snapshot must not reset the recovery clock.
    for name in ("456.partial", "9999999999", "backup"):
        (share / f"etcd-snapshot-cp-1-{name}").write_bytes(b"ignored")
    assert check(share, [tmp_path, share]) == (1, 123)
    (base / "cp-2").symlink_to(tmp_path)
    with pytest.raises(OSError):
        prepare(base, "cp-2", mount_rows, base_inode=inode)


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


def test_only_expected_mount(storage, tmp_path, mount_rows):
    row, = mount_rows
    for wrong in (row.replace("bulk-pool", "fast-pool"), row.replace(" / ", " /subdir ")):
        with pytest.raises(RuntimeError):
            storage["prepare"](tmp_path / "snapshots", "cp-1", [wrong])


def test_replaced_share_cannot_refresh_export(storage, tmp_path, monkeypatch, mount_rows):
    base = tmp_path / "snapshots"
    share = base / "cp-1"
    base.mkdir(mode=0o700)
    share.mkdir(mode=0o700)
    (share / "etcd-snapshot-cp-1-123").write_bytes(b"old")
    root = Path(f"/proc/{os.getpid()}/root") / share.relative_to("/")
    original_stat = Path.stat

    def replace_after_stat(path, *args, **kwargs):
        info = original_stat(path, *args, **kwargs)
        if path == root:
            base.rename(tmp_path / "original")
            share.mkdir(parents=True)
            (share / "etcd-snapshot-cp-1-456").write_bytes(b"new")
        return info

    monkeypatch.setattr(Path, "stat", replace_after_stat)
    assert probe(storage, share, [root], mount_rows) == (1, 123)
    assert (tmp_path / "original").exists()


def test_wrong_mount_id_blocks_creation(storage, tmp_path):
    device = tmp_path.stat().st_dev
    rows = [f"0 2 {os.major(device)}:{os.minor(device)} / {tmp_path} rw - zfs bulk-pool/data rw"]
    with pytest.raises(RuntimeError):
        storage["prepare"](tmp_path / "snapshots", "cp-1", rows)
    assert not (tmp_path / "snapshots").exists()


def test_pruned_snapshot_preserves_backing(storage, tmp_path, monkeypatch, mount_rows):
    share = tmp_path / "snapshots" / "cp-1"
    share.parent.mkdir(mode=0o700)
    share.mkdir(mode=0o700)
    for stamp in (123, 456):
        (share / f"etcd-snapshot-cp-1-{stamp}").write_bytes(b"test")
    original = os.DirEntry.stat

    def prune(entry, **kwargs):
        if entry.name.endswith("-123"):
            (share / entry.name).unlink()
        return original(entry, **kwargs)

    monkeypatch.setattr(os.DirEntry, "stat", prune)
    assert probe(storage, share, [share], mount_rows) == (1, 456)


def test_same_mount_substitution_before_start(storage, tmp_path, mount_rows):
    base = tmp_path / "snapshots"
    base.mkdir(mode=0o700)
    prepare = storage["prepare"]
    inode = base.stat().st_ino
    base.rename(tmp_path / "original")
    base.mkdir(mode=0o700)
    (base / "cp-1").mkdir(mode=0o700)
    with pytest.raises(RuntimeError, match="identity"):
        prepare(base, "cp-1", mount_rows, base_inode=inode)


def test_replacement_before_root_comparison(storage, tmp_path, mount_rows):
    base = tmp_path / "snapshots"
    base.mkdir(mode=0o700)
    share = base / "cp-1"
    share.mkdir(mode=0o700)

    def roots():
        base.rename(tmp_path / "original")
        share.mkdir(parents=True)
        (share / "etcd-snapshot-cp-1-456").write_bytes(b"wrong")
        yield share

    assert probe(storage, share, roots(), mount_rows) == (0, 0)
