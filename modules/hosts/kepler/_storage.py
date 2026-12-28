"""Prepare Kepler's snapshot shares and report what virtiofsd actually serves."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BULK = Path("/bulk")
BASE = BULK / "k3s-etcd-snapshots"
# Kepler bulk-pool/data object verified 2026-12-28. Revalidate after restore.
BASE_INODE = 163840


def mount_id(fd):
    lines = Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines()
    return next(line.split()[1] for line in lines if line.startswith("mnt_id:"))


def bulk_ready(fd, mount=BULK, rows=None):
    device = os.fstat(fd).st_dev
    identity = mount_id(fd)
    expected = [f"{os.major(device)}:{os.minor(device)}", "/", str(mount)]
    if rows is None:
        rows = Path("/proc/self/mountinfo").read_text().splitlines()
    for row in rows:
        fields, fs = row.split(" - ", 1)
        parts = fields.split()
        if (parts[0] == identity and parts[2:5] == expected
                and fs.split()[:2] == ["zfs", "bulk-pool/data"]):
            return True
    return False


def prepare(base, node, rows=None, export=None, mount="mount", base_inode=BASE_INODE):
    # /bulk is user-owned. Only serve the existing private snapshot tree.
    fd = os.open(base.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not bulk_ready(fd, base.parent, rows):
            raise RuntimeError("Expected bulk-pool/data on /bulk")
        device = os.fstat(fd).st_dev
        identity = mount_id(fd)
        for name in (base.name, node):
            child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or info.st_dev != device or mount_id(fd) != identity:
                raise RuntimeError("Unexpected snapshot directory owner or device")
            if name == base.name and info.st_ino != base_inode:
                raise RuntimeError("Unexpected snapshot base identity")
            if stat.S_IMODE(info.st_mode) != 0o700:
                raise RuntimeError("Expected private snapshot directory")
        if export is not None:
            # Pin the open directory, never resolve the user-controlled path again.
            source = Path(f"/proc/self/fd/{fd}")
            subprocess.run([mount, "--no-canonicalize", "--bind", source, export],
                           pass_fds=(fd,), check=True)
            if not source.samefile(export):
                raise RuntimeError("Snapshot bind mount does not match the checked directory")
    finally:
        os.close(fd)


def snapshot(share, roots):
    if share.parent.is_symlink() or share.is_symlink():
        return 0, 0
    for root in roots:
        try:
            fd = os.open(root, os.O_DIRECTORY)
            try:
                if not os.path.samestat(os.fstat(fd), share.stat()):
                    continue
                latest = 0
                prefix = f"etcd-snapshot-{share.name}-"
                with os.scandir(fd) as entries:
                    for entry in entries:
                        if not entry.name.startswith(prefix):
                            continue
                        # Copies change mtime. K3s embeds creation time in scheduled names.
                        stamp = entry.name[len(prefix):]
                        if not stamp.isdecimal() or int(stamp) > time.time():
                            continue
                        try:
                            info = entry.stat(follow_symlinks=False)
                        except FileNotFoundError:
                            continue  # K3s can prune a snapshot during enumeration.
                        if stat.S_ISREG(info.st_mode) and info.st_size:
                            latest = max(latest, int(stamp))
                return 1, latest
            finally:
                os.close(fd)
        except FileNotFoundError:
            continue
    return 0, 0


def share_roots(node):
    # Each virtiofsd service contains several exporters and their sandboxed children.
    pattern = f"system.slice/*/microvm-virtiofsd@{node}.service/cgroup.procs"
    for group in Path("/sys/fs/cgroup").glob(pattern):
        for pid in group.read_text().split():
            yield Path("/proc") / pid / "root"


def attributes(data, status):
    # smartctl's higher bits include historical warnings on otherwise readable disks.
    if status < 0 or status & 7:
        raise ValueError("SMART read failed")
    fields = {
        (231, "SSD_Life_Left"): ("life_left_percent", 1),
        (233, "Flash_Writes_GiB"): ("nand_written_bytes_total", 1 << 30),
        (241, "Lifetime_Writes_GiB"): ("host_written_bytes_total", 1 << 30),
        (244, "Average_Erase_Count"): ("average_erase_cycles", 1),
    }
    values = {}
    for row in data["ata_smart_attributes"]["table"]:
        key = (row["id"], row["name"])
        if key in fields:
            metric, scale = fields[key]
            values[metric] = int(row["raw"]["value"]) * scale
    if len(values) != len(fields) or min(values.values()) < 0 or values["life_left_percent"] > 100:
        raise ValueError("Missing or invalid A400 attributes")
    return values


def collect(nodes):
    for node in nodes:
        try:
            prepare(BASE, node)
            ok, timestamp = snapshot(BASE / node, share_roots(node))
        except (OSError, RuntimeError) as error:
            print(f"Cannot verify {node} snapshot export: {error}", file=sys.stderr)
            ok, timestamp = 0, 0
        yield f'kepler_etcd_snapshot_backing_ok{{node="{node}"}} {ok}'
        yield f'kepler_etcd_snapshot_timestamp_seconds{{node="{node}"}} {timestamp}'

    # Only these Kingston SSDs expose the GiB and erase attributes above.
    for disk in sorted(Path("/dev/disk/by-id").glob("ata-KINGSTON_SA400S37*")):
        if "-part" in disk.name:
            continue
        label = disk.name[-8:]
        if not label.isalnum():
            raise ValueError("Invalid disk ID")
        try:
            result = subprocess.run(["smartctl", "-j", "-A", disk], capture_output=True, timeout=10)
            values = attributes(json.loads(result.stdout), result.returncode)
        except (OSError, subprocess.TimeoutExpired, KeyError, ValueError):
            print(f"Cannot read Kingston SMART attributes for {label}", file=sys.stderr)
            continue
        for key, value in values.items():
            yield f'kepler_ssd_{key}{{disk="{label}"}} {value}'
    yield f"kepler_storage_collection_timestamp_seconds {int(time.time())}"


def publish(directory, nodes):
    content = "\n".join(collect(nodes)) + "\n"
    with tempfile.NamedTemporaryFile(dir=directory, mode="w", delete=False) as tmp:
        tmp.write(content)
        os.fchmod(tmp.fileno(), 0o644)
    os.replace(tmp.name, directory / "kepler-storage.prom")


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        _, _, node, mount, runner = sys.argv
        prepare(BASE, node, export=Path(os.environ["RUNTIME_DIRECTORY"]), mount=mount)
        os.execl(runner, runner)
    elif sys.argv[1] == "collect":
        publish(Path("/var/lib/node-exporter-textfile"), sys.argv[2:])
