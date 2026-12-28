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
