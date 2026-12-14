"""CLI contract with disposable repositories and a scanner boundary double."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/repository-scan.py"


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", repo, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null", *args],
    ).decode().strip()


def commit(repo):
    git(repo, "add", "-f", ".")
    git(repo, "commit", "-qm", "fixture")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / "sample\n.bin").write_text("good")
    for name in (".env.test", "secret.secrets.json", "cert.pem", "sops.yaml", "vault.json"):
        (root / name).write_text("OMIT")
    (root / "link").symlink_to(".env.test")
    db = tmp_path / "db"
    db.mkdir()
    for name in ("main", "daily", "bytecode"):
        (db / f"{name}.cvd").write_text(f"ClamAV-VDB:date:42:1:1:hash:sig:builder:{int(time.time())}")
    # A fake sandbox checks the exported bytes and models per-file scanner responses.
    sandbox = tmp_path / "bwrap"
    sandbox.write_text(f"""#!{sys.executable}
import sys, pathlib
args = sys.argv
assert '--unshare-all' in args
root = pathlib.Path(args[args.index('/snapshot') - 1])
blobs = [p.read_text() for p in root.iterdir()]
assert 'OMIT' not in blobs
if '--redact=100' in args:
    assert 'good' in blobs and 'new' in blobs
    assert '--exit-code=10' in args
    sys.exit(10)
for p in root.iterdir():
    body = p.read_text()
    if body == 'error':
        print('PRIVATE')
        sys.exit(2)
    if body == 'limit':
        print('/snapshot/' + p.name + ': Heuristics.Limits.Exceeded FOUND')
        continue
    if body == 'silent':
        continue
    print('/snapshot/' + p.name + (': PRIVATE FOUND' if body == 'hit' else ': OK'))
sys.exit(int('hit' in blobs or 'limit' in blobs))
""")
    sandbox.chmod(0o755)
    for name in ("clamscan", "gitleaks"):
        (tmp_path / name).symlink_to(sandbox)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    return root


def scan(repo, rev, *args):
    assert SCRIPT.is_file(), "missing offline repository scanner"
    p = subprocess.run([sys.executable, "-IB", SCRIPT, "desktop-nixos", repo, rev,
                        "--database", repo.parent / "db", *args], capture_output=True, check=True)
    assert not p.stderr and b"PRIVATE" not in p.stdout and b"sample" not in p.stdout
    return json.loads(p.stdout)


def test_full_delta_and_hidden_inputs(repo):
    first = commit(repo)
    (repo / "sample\n.bin").write_text("OMIT")
    report = scan(repo, first)
    assert report["outcome"] == "clean" and report["scanned"] == 1
    assert report["excluded"] == {"sensitive": 5, "nonregular": 1}
    assert (repo / "sample\n.bin").read_text() == "OMIT"
    (repo / "sample\n.bin").write_text("good")
    (repo / "add").write_text("hit")
    second = commit(repo)
    delta = scan(repo, second, "--base", first)
    assert delta["mode"] == "delta" and delta["scanned"] == delta["findings"] == 1
    assert delta["outcome"] == "findings"
    assert scan(repo, second, "--base", "0" * 40)["scanned"] == 2


@pytest.mark.parametrize("body,outcome", [
    ("error", "error"), ("silent", "partial"), ("limit", "partial"),
    ("version https://git-lfs.github.com/spec/v1\n", "partial"),
])
def test_no_false_completion(repo, body, outcome):
    (repo / "add").write_text(body)
    result = scan(repo, commit(repo))
    assert result["outcome"] == outcome and result["last_complete"] is None


def test_history_includes_replaced_blobs(repo):
    commit(repo)
    (repo / "sample\n.bin").write_text("new")
    result = scan(repo, commit(repo), "--history")
    assert result["outcome"] == "partial" and result["findings"] == 1
    assert result["staged"] == 2 and result["scanned"] is None
    assert result["last_complete"] is None


def test_empty_delta_is_distinct_from_all_excluded(repo):
    initial = commit(repo)
    result = scan(repo, initial, "--base", initial)
    assert result["outcome"] == "unchanged" and result["scanned"] == 0
    (repo / "sample\n.bin").unlink()
    result = scan(repo, commit(repo))
    assert result["outcome"] == "partial" and result["last_complete"] is None


def test_stale_definitions_prevent_completion(repo):
    header = repo.parent / "db/daily.cvd"
    header.write_text(f"ClamAV-VDB:date:42:1:1:hash:sig:builder:{int(time.time())-864000}")
    result = scan(repo, commit(repo))
    assert result["outcome"] == "partial" and result["last_complete"] is None


def test_cdn_lag_matches_monitoring_policy(repo):
    header = repo.parent / "db/daily.cvd"
    header.write_text(f"ClamAV-VDB:date:42:1:1:hash:sig:builder:{int(time.time())-259200}")
    assert scan(repo, commit(repo))["outcome"] == "clean"
