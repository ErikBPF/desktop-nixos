"""Exercise the evaluated unit against real filesystem aliases."""
import subprocess
from pathlib import Path


def test_worker_owns_its_image(tmp_path):
    script = subprocess.check_output(
        ["nix", "eval", "--raw",
         '.#nixosConfigurations.kepler.config.systemd.services."kepler-vm-storage@w-3".script'],
        cwd=Path(__file__).parents[2], text=True,
    )
    # Only the ZFS and filesystem type probes need a host fixture.
    probes = """
findmnt() { echo fast-pool/kepler-vms16; }
zfs() { echo 16384; }
blkid() { echo ext4; }
"""
    def accepted():
        command = probes + script.replace("/fast/microvms", str(tmp_path))
        return subprocess.run(["bash", "-c", command]).returncode == 0

    worker = tmp_path / "w-3"
    image = worker / "root.img"
    worker.mkdir()
    assert not accepted()
    with image.open("wb") as disk:
        disk.truncate(128 << 30)
    assert accepted()
    peer = tmp_path / "w-2"
    worker.rename(peer)
    worker.symlink_to(peer)
    assert not accepted()
    worker.unlink()
    worker.mkdir()
    image.hardlink_to(peer / "root.img")
    assert not accepted()


def test_provision_only_a_new_worker(tmp_path, monkeypatch):
    source = Path(__file__).parents[2] / "scripts/kepler-new-worker.sh"
    assert source.is_file()
    command = source.read_text().replace("/fast/microvms", str(tmp_path))
    probes = """
findmnt() { echo fast-pool/kepler-vms16; }
zfs() { echo 16384; }
sudo() { shift 2; "$@"; }
mkfs.ext4() { test -z "$FAIL_FORMAT" || return 1; echo formatted >> "$1"; }
export -f mkfs.ext4
"""
    def prepare(name):
        return subprocess.run(["bash", "-c", probes + command, "test", name]).returncode

    for name in ("cp-1", "w-3", "w-4/../w-1"):
        assert prepare(name) != 0
    monkeypatch.setenv("FAIL_FORMAT", "yes")
    assert prepare("w-4") != 0
    assert not list(tmp_path.iterdir())
    monkeypatch.setenv("FAIL_FORMAT", "")
    assert prepare("w-4") == 0
    image = tmp_path / "w-4/root.img"
    assert image.stat().st_size == (128 << 30) + len("formatted\n")
    assert prepare("w-4") != 0
    image.unlink()
    assert prepare("w-4") != 0
    assert not image.exists()
