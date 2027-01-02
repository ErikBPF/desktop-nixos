"""Exercise the private Conduit handoff without a live credential or SSH connection."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
FIELD = "ROMOZINHA_CONDUIT_TOKEN"


def test_conduit_seed(tmp_path):
    recipe = (ROOT / "just/hermes.just").read_text()
    assert "seed-romozinha-conduit handoff:" in recipe
    assert "python3 -I scripts/seed-romozinha-conduit.py {{quote(handoff)}}" in recipe
    handoff = tmp_path / "mobile.secrets.json"
    fixture = {FIELD: "X" * 43}
    handoff.write_text(json.dumps(fixture))
    handoff.chmod(0o600)
    sops = tmp_path / "sops"
    sops.write_text("#!/bin/sh\necho synthetic-operator\n")
    sops.chmod(0o700)
    ssh = tmp_path / "ssh"
    ssh.write_text('''#!/usr/bin/env python3
import json, os, pathlib, shlex, sys
assert "synthetic-operator" not in str(sys.argv) and "X" * 43 not in str(sys.argv)
name = "argus-ntfy" if os.environ.get("ARGUS") else "romozinha-ntfy" if os.environ.get("PUBLISHER") else "romozinha-conduit"
assert "127.0.0.1:8200/v1/secret/data/home/" + name in sys.argv[-1]
config = [shlex.split(line) for line in sys.stdin]
assert ["header", "=", "X-Vault-Token: synthetic-operator"] in config
db = pathlib.Path(__file__).with_name("db")
post = [json.loads(line[-1]) for line in config if line[0] == "data-binary"]
if post:
    assert not db.exists() and post[0]["options"] == {"cas": 0}
    db.write_text(json.dumps(post[0]["data"]))
    print("{}")
    print(200)
elif os.environ.get("DENY"):
    print("{}")
    print(403)
elif db.exists():
    print(json.dumps({"data": {"data": json.loads(db.read_text())}}))
    print(200)
else:
    print("{}")
    print(404)
''')
    ssh.chmod(0o700)

    def seed(success, *args, **extra):
        env = dict(os.environ, PATH=str(tmp_path) + os.pathsep + os.environ["PATH"], **extra)
        result = subprocess.run([sys.executable, "-I", "scripts/seed-romozinha-conduit.py", str(handoff), *args],
                                cwd=ROOT,
                                capture_output=True, text=True, env=env)
        output = result.stdout + result.stderr
        assert "synthetic-operator" not in output and fixture[FIELD] not in output
        assert (result.returncode == 0) == success, output

    db = tmp_path / "db"
    seed(False, DENY="1")
    handoff.chmod(0o644)
    seed(False)
    handoff.chmod(0o600)
    handoff.write_text(json.dumps(dict(fixture, extra="unexpected")))
    seed(False)
    assert not db.exists()
    handoff.write_text(json.dumps(fixture))
    symlink = tmp_path / "link"
    handoff.rename(symlink)
    handoff.symlink_to(symlink)
    seed(False)
    handoff.unlink()
    symlink.rename(handoff)
    seed(True)
    seed(True)
    assert json.loads(db.read_text()) == json.loads(handoff.read_text()) == fixture
    db.write_text("{}")
    seed(False)
    assert db.read_text() == "{}"

    db.unlink()
    handoff.write_text(json.dumps({"NTFY_PUBLISHER_PASSWORD": "Y" * 43,
                                   "NTFY_SUBSCRIBER_PASSWORD": "Z" * 43}))
    seed(False)
    seed(True, "--publisher", PUBLISHER="1")
    assert json.loads(db.read_text()) == {"NTFY_PUBLISHER_PASSWORD": "Y" * 43}

    db.unlink()
    seed(False, "--argus", ARGUS="1")
    handoff.write_text(json.dumps({"ARGUS_NTFY_PASSWORD": "X" * 43}))
    seed(False)
    seed(True, "--argus", ARGUS="1")
    assert json.loads(db.read_text()) == {"ARGUS_NTFY_PASSWORD": "X" * 43}
