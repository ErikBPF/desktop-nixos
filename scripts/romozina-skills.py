"""Build a deterministic private skill bundle and stage it outside the Nix store."""
import hashlib
import io
import ipaddress
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile

PIN = Path(__file__).parents[1] / "modules/hosts/discovery/romozina-skills.json"


def bundle(data):
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as source:
        for entry in source:
            name = entry.name.partition("/")[2]
            if entry.isdir() or not name.startswith(("meta/", "research/", "development/homelab-repo-ops/",
                                                     "development/docs-search/")):
                continue
            if not re.fullmatch(r"[a-z0-9-]+/[a-z0-9-]+/(SKILL[.]md|scripts/[a-z0-9_-]+[.](sh|py))", name):
                if ".." in name.split("/"):
                    raise ValueError("unsafe skill path")
                continue
            if not entry.isfile() or name in files or entry.size > 1024 * 1024:
                raise ValueError("invalid skill file")
            files[name] = source.extractfile(entry).read()
    if "development/homelab-repo-ops/SKILL.md" not in files:
        raise ValueError("missing repository guidance")
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, content in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.mode = 0o755 if "/scripts/" in name else 0o644
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return output.getvalue()


def fetch(rev):
    if not re.fullmatch("[a-f0-9]{40}", rev):
        raise ValueError("expected a full commit")
    return bundle(subprocess.check_output(["gh", "api", f"repos/ErikBPF/hermes-skills/tarball/{rev}"]))


if __name__ == "__main__":
    pin = json.loads(PIN.read_text())
    rev = pin["rev"]
    payload = fetch(rev)
    digest = hashlib.sha256(payload).hexdigest()
    if digest != pin["sha256"]:
        sys.exit("private skill bundle checksum mismatch")
    if sys.argv[1:] == ["--check"]:
        sys.exit(0)
    host = ipaddress.ip_address(sys.argv[1])
    # Only validated hex identifiers are interpolated. Never unpack before verification.
    command = f"""
set -euo pipefail
export PATH=/run/current-system/sw/bin
umask 077
base=/var/lib/romozina-skills
install -d -m 0700 "$base"
stage=$(mktemp -d "$base/.staging.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
cat > "$stage/archive"
echo '{digest}  '"$stage/archive" | sha256sum --check --status
mkdir "$stage/files"
tar -xf "$stage/archive" -C "$stage/files"
chmod 0700 "$stage/files"
find "$stage/files" -mindepth 1 -type d -exec chmod 0755 {{}} +
find "$stage/files" -type f -exec chmod a+r {{}} +
if test -e "$base/{rev}"; then
    test ! -L "$base/{rev}"
    find "$stage/files" -printf '%P %y %U %G %m\\0' | sort -z > "$stage/expected"
    find "$base/{rev}" -printf '%P %y %U %G %m\\0' | sort -z > "$stage/current"
    cmp -s "$stage/expected" "$stage/current"
    diff --no-dereference -qr "$stage/files" "$base/{rev}"
else
    mv -T "$stage/files" "$base/{rev}"
fi
"""
    subprocess.run(["ssh", "-p", "2222", f"erik@{host}", "sudo -n bash -c " + shlex.quote(command)],
                   input=payload, check=True)
