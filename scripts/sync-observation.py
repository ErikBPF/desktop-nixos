"""Read Kepler user-service and rootless Podman evidence. Emit only bounded fields."""

import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path

STABLE = "/run/current-system/sw/libexec/podman/catatonit"


def sync_state(active, sub, result, restarts):
    if active == "activating" and sub.startswith("auto-restart"):
        return "restart-loop" if restarts >= 2 else "retrying"
    if active == "failed":
        return "failed"
    if active == "active" and sub == "exited" and result == "success":
        return "ok"
    return "unknown"


def init_state(base, cid, path):
    if (
        not re.fullmatch("[a-f0-9]{64}", cid)
        or path != base / cid / "userdata/config.json"
    ):
        return "unknown"
    try:
        if (
            not path.is_file()
            or path.stat().st_uid != os.getuid()
            or path.resolve() != path
        ):
            return "unknown"
        # OCI specs can contain credentials. Project only the init mount locally.
        mounts = json.loads(path.read_bytes())["mounts"]
        (source,) = [
            m["source"] for m in mounts if m["destination"] == "/run/podman-init"
        ]
    except (OSError, KeyError, ValueError, TypeError, RuntimeError):
        return "unknown"
    if source == STABLE:
        return "stable"
    if isinstance(source, str) and re.fullmatch(
        "/nix/store/[^/]+/libexec/podman/catatonit", source
    ):
        return "pinned"
    return "unknown"


def read(*args):
    return subprocess.check_output(
        args, text=True, stderr=subprocess.DEVNULL, timeout=30
    )


def report():
    result = {"sync": "unknown", "init": None, "executable": os.access(STABLE, os.X_OK)}
    try:
        fields = dict(
            line.split("=", 1)
            for line in read(
                "systemctl",
                "--user",
                "show",
                "podman-compose-sync.service",
                "-p",
                "ActiveState,SubState,Result,NRestarts",
            ).splitlines()
        )
        count = int(fields["NRestarts"])
        result["sync"] = sync_state(
            fields["ActiveState"], fields["SubState"], fields["Result"], count
        )
        result["restarts"] = count
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        pass

    try:
        ids = read("podman", "ps", "-aq", "--no-trunc").split()
        if not ids or not all(re.fullmatch("[a-f0-9]{64}", cid) for cid in ids):
            return result
        lines = read(
            "podman",
            "inspect",
            "--type",
            "container",
            "--format",
            "{{if .HostConfig.Init}}{{.Id}} {{.OCIConfigPath}}{{else}}skip{{end}}",
            *ids,
        ).splitlines()
        if len(lines) != len(ids):
            return result
        base = Path.home() / ".local/share/containers/storage/overlay-containers"
        counts = Counter(stable=0, pinned=0, unknown=0)
        for line in lines:
            if line != "skip":
                cid, _, path = line.partition(" ")
                counts[init_state(base, cid, Path(path))] += 1
        result["init"] = counts
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return result


if __name__ == "__main__":
    print(json.dumps(report()))
