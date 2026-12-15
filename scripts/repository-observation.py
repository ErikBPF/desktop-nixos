"""Scan pre-fetched local main refs. Store only the scanner's bounded JSON."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

TARGETS = ("desktop-nixos", "servarr", "homelab-iac", "homelab-gitops")
SCANNER = Path(__file__).with_name("repository-scan.py")


def write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data) + "\n")
    temp.replace(path)


def scan(name, repo, revision, database, mode):
    flags = ["--database", database] if mode == "clamav" else ["--" + mode]
    raw = subprocess.check_output(
        [sys.executable, "-IB", SCANNER, name, repo, revision, *flags],
        text=True,
        stderr=subprocess.DEVNULL,
        timeout=660,
    )
    result = json.loads(raw)
    if (
        not isinstance(result, dict)
        or result.get("revision") != revision
        or result.get("findings") is None
    ):
        raise ValueError
    return result


def observe(root, database, state, cadence, targets=TARGETS):
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    modes = ("history",) if cadence == "history" else ("clamav", "gitleaks")
    success = True
    for name in targets:
        repo = root / name
        receipt = {"started": int(time.time()), "outcome": "error"}
        try:
            revision = subprocess.check_output(
                [
                    "git",
                    "--no-lazy-fetch",
                    "--no-replace-objects",
                    "-C",
                    repo,
                    "rev-parse",
                    "--verify",
                    "refs/remotes/origin/main^{commit}",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=30,
            ).strip()
            if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", revision):
                raise ValueError
            receipt["revision"] = revision
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        else:
            receipt["outcome"] = "reported"
            for mode in modes:
                try:
                    result = scan(name, repo, revision, database, mode)
                    receipt[mode] = result
                    if mode == "clamav":
                        if result.get("outcome") not in ("clean", "findings"):
                            raise ValueError
                        write(state / f"{name}-complete.json", result)
                    elif (
                        result.get("outcome") != "partial"
                        or result.get("matches") is None
                    ):
                        raise ValueError
                except (OSError, ValueError, subprocess.SubprocessError):
                    receipt["outcome"] = "error"
        receipt["finished"] = int(time.time())
        try:
            write(state / f"{name}-{cadence}.json", receipt)
        except OSError:
            success = False
        success &= receipt["outcome"] == "reported"
    return success


if __name__ == "__main__":
    os.umask(0o077)
    root, database, state, cadence = sys.argv[1:]
    if cadence not in ("daily", "history"):
        sys.exit("Expected daily or history")
    sys.exit(0 if observe(Path(root), Path(database), Path(state), cadence) else 1)
