"""Pin main refs before scanning. Store only the scanner's bounded JSON."""

import json
import os
import re
import subprocess
import sys
import tempfile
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


def fetch_public(repo, name):
    # No operator Git configuration, hooks, SSH agent or credential helpers.
    env = {
        "PATH": os.environ["PATH"],
        "HOME": "/dev/null",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https",
        "GIT_SSL_CAINFO": "/etc/ssl/certs/ca-certificates.crt",
    }
    for command in (
        ["init", "--template=", repo],
        [
            "-C",
            repo,
            "-c",
            "http.followRedirects=false",
            "-c",
            "credential.helper=",
            "-c",
            "http.extraHeader=",
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            f"https://github.com/ErikBPF/{name}.git",
            "+refs/heads/main:refs/remotes/origin/main",
        ],
    ):
        subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", *command],
            check=True,
            timeout=150,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def observe(root, database, state, cadence, targets=TARGETS, *, refresh=False):
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    modes = ("history",) if cadence == "history" else ("clamav", "gitleaks")
    success = True
    for name in targets:
        repo = root / name
        receipt = {"started": int(time.time()), "outcome": "error", "remote": "unknown"}
        if refresh and name in ("desktop-nixos", "homelab-iac", "homelab-gitops"):
            mirror = state / "public" / cadence / name
            try:
                fetch_public(mirror, name)
            except (OSError, subprocess.SubprocessError):
                receipt["remote"] = "failed"
                success = False
            else:
                repo = mirror
                receipt["remote"] = "fetched"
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


def count(value):
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError
    return value


def metrics(report, name, cadence):
    values = {"healthy": 0, "timestamp_seconds": 0}
    try:
        values["timestamp_seconds"] = count(report["finished"])
        revision = report["revision"]
        if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", revision):
            raise ValueError
        healthy = report["outcome"] == "reported" and report["remote"] == (
            "unknown" if name == "servarr" else "fetched"
        )
    except (KeyError, TypeError, ValueError):
        return values

    if cadence == "daily":
        try:
            av = report["clamav"]
            if not (
                av["revision"] == revision
                and av["repository"] == name
                and av["mode"] == "full"
            ):
                raise ValueError
            values["malware"] = count(av["findings"])
            healthy &= (
                av["outcome"] == "clean"
                and not values["malware"]
                and count(av["scanned"]) == count(av["staged"]) > 0
                and count(av["definition_age_seconds"]) <= 345600
            )
        except (KeyError, TypeError, ValueError):
            healthy = False

    try:
        leaks = report["history" if cadence == "history" else "gitleaks"]
        # Directory mode always reports partial. Distinguish actual staging gaps.
        remaining = count(leaks["matches"]) - count(leaks["reviewed"])
        if not (
            leaks["revision"] == revision
            and leaks["repository"] == name
            and leaks["mode"] == ("history" if cadence == "history" else "gitleaks")
            and leaks["outcome"] == "partial"
            and remaining >= 0
            and count(leaks["findings"]) == int(remaining > 0)
        ):
            raise ValueError
        values["unreviewed"] = remaining
        healthy &= (
            count(leaks["staged"]) > 0
            and isinstance(leaks["excluded"], dict)
            and not any(
                leaks["excluded"].get(k) for k in ("lfs", "limit", "unverified")
            )
        )
        values["healthy"] = int(healthy)
    except (KeyError, TypeError, ValueError):
        pass
    return values


def publish(state, cadence, directory):
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as output:
        descriptions = {
            "healthy": "Last observation passed collection and safety checks.",
            "timestamp_seconds": "Unix time of the last observation.",
            "unreviewed": "Gitleaks matches outside the exact review list.",
            "malware": "ClamAV findings in the daily snapshot.",
        }
        for name in TARGETS:
            try:
                report = json.loads((state / f"{name}-{cadence}.json").read_bytes())
            except (OSError, ValueError, RecursionError):
                report = {}
            labels = f'{{source="{cadence}",repository="{name}"}}'
            for key, value in metrics(report, name, cadence).items():
                metric = f"homelab_observation_{key}"
                if key in descriptions:
                    print(f"# HELP {metric} {descriptions.pop(key)}", file=output)
                    print(f"# TYPE {metric} gauge", file=output)
                print(f"{metric}{labels} {value}", file=output)
        os.fchmod(output.fileno(), 0o644)
    os.replace(output.name, directory / f"repository_{cadence}.prom")


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "--metrics":
        _, _, state, cadence, directory = sys.argv
        if cadence not in ("daily", "history"):
            sys.exit("Expected daily or history")
        publish(Path(state), cadence, Path(directory))
        sys.exit(0)
    root, database, state, cadence, *options = sys.argv[1:]
    if options not in ([], ["--refresh-public"]):
        sys.exit("Expected --refresh-public or no option")
    if cadence not in ("daily", "history"):
        sys.exit("Expected daily or history")
    sys.exit(
        0
        if observe(
            Path(root), Path(database), Path(state), cadence, refresh=bool(options)
        )
        else 1
    )
