"""Offline, report-only scans of pinned Git objects in a trusted local mirror."""
import argparse
import hashlib
import json
import os
import re
import resource
import runpy
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path

integrity = runpy.run_path(str(Path(__file__).resolve().parents[1] / "modules/services/_host-integrity-run.py"))
SENSITIVE = re.compile(rb"secret|credential|sops|vault|openbao|password|token|(?:^|/)\.env|"
                       rb"(?:^|/)(?:\.ssh|\.gnupg|id_rsa|id_ed25519|id_ecdsa|id_dsa|kubeconfig|\.netrc|\.npmrc)|"
                       rb"\.(?:pem|key|pfx|p12|p8|crt|cer|der|csr|jks|kdbx|age|gpg|tfstate.*)$", re.IGNORECASE)
CACHES = {b".git", b".cache", b"node_modules", b"graphify-out", b"worktrees", b".direnv", b".terraform"}
LFS_HEADERS = (
    b"version https://git-lfs.github.com/spec/v1",
    b"version https://hawser.github.com/spec/v1",
    b"version http://git-media.io/v/2",
)


def stage(args, report, directory, deadline):
    def git(*argv, data=None):
        return subprocess.run(
            ["git", "--no-lazy-fetch", "--no-replace-objects", "-c", "core.hooksPath=/dev/null",
             "-C", args.repo, *argv], input=data, check=True, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=deadline - time.monotonic(),
        ).stdout

    if git("rev-parse", "--show-prefix") != b"\n":
        raise ValueError("expected repository root")
    storage = git("rev-parse", "--show-object-format=storage").strip()
    width = {b"sha1": 40, b"sha256": 64}.get(storage)
    if not width:
        raise ValueError("unsupported object format")

    def pinned(oid):
        return len(oid) == width and re.fullmatch("[a-f0-9]+", oid)

    if not pinned(args.revision) or git("cat-file", "-t", args.revision) != b"commit\n":
        raise ValueError("expected pinned commit")
    report["revision"] = args.revision
    excluded = report["excluded"]
    if args.history:
        if git("rev-parse", "--is-shallow-repository").strip() != b"false":
            raise ValueError("incomplete history")
        raw = git("log", "--format=", "--root", "-m", "--raw", "--no-abbrev", "-z",
                  "--no-renames", "--no-ext-diff", "--no-textconv", "--diff-filter=AMT", args.revision, "--")
        fields = iter(raw.split(b"\0")[:-1])
        entries = ((header.split()[1], header.split()[3], name) for header, name in zip(fields, fields, strict=True))
    else:
        changed = None
        if args.base and pinned(args.base):
            try:
                git("merge-base", "--is-ancestor", args.base, args.revision)
            except subprocess.CalledProcessError:
                pass  # Missing or divergent baselines require a full scan.
            else:
                report.update(mode="delta", base=args.base)
                changed = set(git("diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
                                  "--no-textconv", args.base, args.revision, "--").split(b"\0"))
        tree = git("ls-tree", "-rz", args.revision).split(b"\0")[:-1]
        entries = ((row[:6], row.partition(b"\t")[0].split()[2], row.partition(b"\t")[2]) for row in tree
                   if changed is None or row.partition(b"\t")[2] in changed)

    objects = {}
    for mode, oid, name in entries:
        if mode not in (b"100644", b"100755"):
            excluded["nonregular"] += 1
        elif SENSITIVE.search(name):
            excluded["sensitive"] += 1
        elif CACHES.intersection(name.lower().split(b"/")):
            excluded["cache"] += 1
        else:
            objects[oid] = None
    if not objects:
        return
    sizes = git("cat-file", "--batch-check=%(objectsize)", data=b"\n".join(objects) + b"\n")
    total = 0
    for oid, size in zip(objects, sizes.splitlines(), strict=True):
        size = int(size)
        if size > 32 << 20 or total + size > 256 << 20 or report["staged"] >= 20000:
            excluded["limit"] += 1
            continue
        blob = git("cat-file", "blob", oid)
        total += size
        if blob.startswith(LFS_HEADERS):
            excluded["lfs"] += 1
            continue
        if not blob:
            excluded["empty"] += 1
            continue
        (directory / str(report["staged"])).write_bytes(blob)
        report["staged"] += 1


# Servarr f4fc4f7, Cosmo 1.1 through 1.5. Each pair of hits consists solely
# of NUL-separated PEM parser delimiters. Never ignore a firmware path or rule.
COSMO_LINES = {
    "75c1bf1ec81a78a9d06e94bd083a081cfa5e3927f7890d9e8da4410eaa998532": 1129,
    "24000aff7b61af827c389e43232e5814b30d053c50e985b118f497b1ddb47d9e": 1128,
    "ca33a7d8f7d0f6735772c10b702d672754cbf95785dbdd5382866c21bdb91bbc": 1128,
    "7ceae5206a6da08509a143290aeef520ea9a2cebbf6458ec06f6ff2262242b6c": 1130,
    "4a582f70a75793b1f72cc48122eccf01adcbe92a5a59522da6da0b0d656f9b8f": 1128,
}


# Review credit applies only to these exact committed bytes and coordinates.
REVIEWED_SPANS = {
    # Podman image reference in the Orion benchmark
    ("servarr", "4e8a02160f38c889e847654f75daf38fc8c9ab43bce5122f17e245d53b0e5a31"): "generic-api-key 6 35 6 70",
    # Discord allowed user IDs
    ("desktop-nixos", "4bd23d11c25a3f1e1b6a8fbbd7991183476b8f6b5613dc1ab57d0eea6324f570"): "discord-client-id 106 10 106 53",
    # Kepler migration prerequisites in prose
    ("desktop-nixos", "ef799497290401739014dcb288104faec4f9ae8b4f9861816d91724949624ea0"): "generic-api-key 56 45 56 85",
    # Synthetic PEM delimiters around a non-key test string
    ("desktop-nixos", "6b17ae85e0218e1a7dbcf9047e74e6ab31dcef4422098dbe4748d5a04c5fa8fc"): "private-key 399 15 401 39",
    # Provider signing key fingerprint
    ("homelab-iac", "8b398e60a893d03181beb48adfbc0302964a72ca5e2f2a38c7838e15b41ab268"): "generic-api-key 7 5 7 72",
    # Authentik signing key object UUID
    ("homelab-iac", "5be529950c34ad26f330d94eba4dfb12de10ccd17a1435a4f36c06892bbc3888"): "generic-api-key 36 4 36 70",
    # Contract fixture for the same public UUID
    ("homelab-iac", "c899dbf2f599ec136919038bb3bb5e0de8b308ef2aa5b29f824c4e02c523c402"): "generic-api-key 219 43 219 94",
    # Discord allowed user IDs
    ("servarr", "1f89701a5dcf935f8358b702e6c49eda09af4ba58d5737428e6d3f99eae5f494"): "discord-client-id 84 10 84 49",
    # Guide with a placeholder authorization header
    ("servarr", "d3716883db9fc21ab356c3100b7f2a40a1a68d80d5025921c369f57df47932ca"): "curl-auth-header 198 2 203 41",
}


def reviewed_match(repository, digest, span):
    if repository == "servarr" and digest in COSMO_LINES:
        line = COSMO_LINES[digest]
        return span in (f"private-key {line} 682 {line} 798", f"private-key {line} 800 {line} 900")
    return REVIEWED_SPANS.get((repository, digest)) == span


def summarize_matches(report, directory, code, output):
    matches = output.splitlines()
    if code != (10 if matches else 0):
        raise ValueError("inconsistent Gitleaks result")
    digests = {}
    unreviewed = []
    for row in matches:
        match = re.fullmatch(r"/snapshot/([0-9]+) ([^ ]+ [0-9]+ [0-9]+ [0-9]+ [0-9]+)", row)
        if not match or int(match[1]) >= report["staged"]:
            raise ValueError("invalid Gitleaks metadata")
        index, span = match.groups()
        if index not in digests:
            digests[index] = hashlib.sha256((directory / index).read_bytes()).hexdigest()
        if not reviewed_match(report["repository"], digests[index], span):
            unreviewed.append(f"{digests[index]} {span}")
    # One order-independent aggregate for the private receipt. No matched text.
    identity = hashlib.sha256("\n".join(sorted(unreviewed)).encode()).hexdigest()
    report.update(scanned=None, matches=len(matches), reviewed=len(matches) - len(unreviewed),
                  findings=int(bool(unreviewed)), unreviewed_set=identity)


def scan(args, report, directory, deadline):
    cmd = ["bwrap", "--die-with-parent", "--unshare-all", "--ro-bind", "/nix/store", "/nix/store",
           "--dev", "/dev", "--proc", "/proc", "--size", str(512 << 20), "--tmpfs", "/tmp",
           "--ro-bind", str(directory), "/snapshot", "--clearenv", "--setenv", "HOME", "/tmp"]
    gitleaks = args.history or args.gitleaks
    tool = shutil.which("gitleaks" if gitleaks else "clamscan")
    if not tool:
        raise ValueError("unavailable")
    executable = str(Path(tool).resolve())
    if gitleaks:
        template = Path(__file__).resolve().with_name("gitleaks-metadata.tmpl")
        cmd += ["--ro-bind", str(template), "/template", executable, "dir", "--redact=100",
                "--no-banner", "--exit-code=10", "--log-level=error", "--report-format=template",
                "--report-template=/template", "--report-path=-", "/snapshot"]
    else:
        db = integrity["database"](args.database)
        report["definition_age_seconds"] = int(time.time() - db["published"])
        options = []
        for item in db["selected"].values():
            target = "/db/" + Path(item["path"]).name
            cmd += ["--ro-bind", item["path"], target]
            options.append("--database=" + target)
        cmd += [executable, *options, "--stdout", "--no-summary", "--alert-encrypted=yes",
                "--alert-exceeds-max=yes", "--max-filesize=32M", "--max-scansize=128M",
                "--max-files=1000", "--max-recursion=12", "--max-scantime=0", "/snapshot"]
    if not report["staged"]:
        return
    code, output = integrity["command"](cmd, deadline, {"outputMaxBytes": 4 << 20})
    if gitleaks:
        summarize_matches(report, directory, code, output)
        return
    seen = set()
    for line in output.splitlines():
        match = re.fullmatch(r"/snapshot/(\d+): (OK|.+ FOUND)", line)
        if not match or int(match[1]) >= report["staged"] or match[1] in seen:
            report["excluded"]["unverified"] += 1
            continue
        seen.add(match[1])
        if match[2].startswith(("Heuristics.Limits.", "Heuristics.Encrypted.")):
            report["excluded"]["limit"] += 1
        else:
            report["scanned"] += 1
            report["findings"] += int(match[2] != "OK")
    if code not in (0, 1) or (code == 1 and not report["findings"] and not report["excluded"]["limit"]):
        raise ValueError("scan failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=["desktop-nixos", "servarr", "homelab-iac", "homelab-gitops"])
    parser.add_argument("repo", type=Path)
    parser.add_argument("revision")
    parser.add_argument("--database", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--base")
    mode.add_argument("--history", action="store_true")
    mode.add_argument("--gitleaks", action="store_true")
    args = parser.parse_args()
    if not (args.history or args.gitleaks or args.database):
        parser.error("--database required for ClamAV")
    start = time.monotonic()
    report = {"repository": args.name, "mode": "history" if args.history else "gitleaks" if args.gitleaks else "full", "revision": None,
                  "definition_age_seconds": None, "staged": 0, "scanned": 0, "findings": 0, "excluded": Counter(),
                  "outcome": "error", "last_complete": None}
    try:
        path = os.environ["PATH"]
        os.environ.clear()
        os.environ.update(PATH=path, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                          GIT_ALLOW_PROTOCOL="", LC_ALL="C")
        with tempfile.TemporaryDirectory() as directory:
            stage(args, report, Path(directory), start + 600)
            scan(args, report, Path(directory), start + 600)
        partial = (report["staged"] != report["scanned"] or (report["definition_age_seconds"] or 0) > 345600
                   or any(report["excluded"][key] for key in ("lfs", "limit", "unverified")))
        if not report["staged"] and report["mode"] == "delta" and not report["excluded"] and not partial:
            report["outcome"] = "unchanged"
        elif partial or not report["staged"]:
            report["outcome"] = "partial"
        else:
            report.update(outcome="findings" if report["findings"] else "clean", last_complete=int(time.time()))
    except (OSError, ValueError, RuntimeError, MemoryError, subprocess.SubprocessError):
        pass
    report["duration_seconds"] = round(time.monotonic() - start, 3)
    print(json.dumps(report))


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    main()
