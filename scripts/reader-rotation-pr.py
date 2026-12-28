"""Publish a single supervised reader rotation from the trusted SOPS writer."""
import base64
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
REPO = "ErikBPF/desktop-nixos"
STORE = "secrets/sops/secrets.yaml"
WRITER = ROOT / "scripts/capture-harbor-fleet-publisher-secret-id.py"
READERS = runpy.run_path(str(WRITER))["READERS"]


def github(endpoint, payload=None):
    args = ["gh", "api", "--hostname", "github.com", f"repos/{REPO}" + ("/" + endpoint if endpoint else "")]
    if payload is not None:
        method = "PUT" if endpoint.startswith("contents/") else "POST"
        args.extend(["--method", method, "--input", "-"])
    data = json.dumps(payload).encode() if payload is not None else b""
    return json.loads(subprocess.check_output(args, input=data, stderr=subprocess.DEVNULL, timeout=45))


def approve(alias):
    with open("/dev/tty", "w") as tty:
        tty.write(f"Type {alias} to issue one overlapping SecretID and publish its encrypted PR: ")
    with open("/dev/tty") as tty:
        return tty.readline().rstrip("\n") == alias


def prepare(alias):
    subprocess.run([sys.executable, str(WRITER), "--prepare", alias,
                    "--exclusive-secret-store"], check=True, cwd=ROOT)


def verify_candidate(original, candidate, field):
    # Compare bytes because a YAML parser silently drops comments and duplicate keys.
    cipher = r"ENC\[AES256_GCM,data:[A-Za-z0-9+/=]+,iv:[A-Za-z0-9+/=]+,tag:[A-Za-z0-9+/=]+,type:str\]"
    allowed = {
        field: cipher,
        "    mac": cipher,
        "    lastmodified": r'"[0-9T:Z-]+"',
    }
    changed = set()
    for old, new in zip(original.splitlines(True), candidate.splitlines(True), strict=True):
        if old == new:
            continue
        key, _, value = new.decode().removesuffix("\n").partition(": ")
        if (key not in allowed or key in changed or not old.startswith((key + ": ").encode())
                or not re.fullmatch(allowed[key], value)):
            raise ValueError
        changed.add(key)
    if field not in changed:
        raise ValueError


def rotate(alias, store, revision, confirm, issue, api):
    if alias not in READERS or not api("")["permissions"]["push"]:
        raise ValueError
    if api("git/ref/heads/main")["object"]["sha"] != revision:
        raise ValueError
    original = store.read_bytes()
    field = READERS[alias][1] + "_secret_id"
    if not confirm(alias) or api("git/ref/heads/main")["object"]["sha"] != revision:
        raise ValueError
    branch = f"rotate/{alias}-{revision[:12]}"
    if api("git/matching-refs/heads/" + branch):
        raise ValueError
    remote = api(f"contents/{STORE}?ref={revision}")
    if base64.b64decode(remote["content"]) != original or store.read_bytes() != original:
        raise ValueError

    # The writer reserves a durable hold. Do not retry it on publication errors.
    issue(alias)
    candidate = store.read_bytes()
    verify_candidate(original, candidate, field)

    if api("git/ref/heads/main")["object"]["sha"] != revision:
        raise ValueError
    title = f"Stage overlapping credentials for {alias}"
    api("git/refs", {"ref": "refs/heads/" + branch, "sha": revision})
    api("contents/" + STORE, {"message": title, "branch": branch, "sha": remote["sha"],
                            "content": base64.b64encode(candidate).decode()})
    body = f"""## Context
The operator approved a single rotation for {alias} at {revision}.
## Behavior changes
The reader can use a new SecretID after deployment. Both generations overlap.
## What changed
Only the encrypted {field} and SOPS integrity metadata changed.
## Tests and evidence
The writer checked the stored deadline, role binding, replacement lookup and encrypted readback.
Publication checked the isolated diff. CI and live consumer verification remain pending.
## Risks and rollback
Keep the prior valid ID through a full day of observed health. Revert only while it is valid.
## Next steps
Review and recheck overlap before deployment. Verify fresh authentication for every consumer.
Follow docs/behaviors/security-observation/reader-rotation.md. Retirement requires separate approval.
"""
    return api("pulls", {"title": title, "head": branch, "base": "main", "body": body})["html_url"]


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if len(sys.argv) != 2 or sys.stdin.isatty():
            raise ValueError

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=ROOT, stdin=subprocess.DEVNULL).strip()

        if git("status", "--porcelain") or (ROOT / STORE).is_symlink():
            raise ValueError
        print(rotate(sys.argv[1], ROOT / STORE, git("rev-parse", "HEAD").decode(), approve, prepare, github))
    except (Exception, KeyboardInterrupt):
        sys.exit("Stopped. Check the private hold, encrypted checkout and remote branch before any retry.")
