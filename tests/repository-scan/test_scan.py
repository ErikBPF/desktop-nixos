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
    assert '--report-template=/template' in args
    print('/snapshot/0 generic-api-key 6 35 6 70')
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


@pytest.mark.parametrize("version", ["https://hawser.github.com/spec/v1", "http://git-media.io/v/2"])
def test_legacy_lfs_is_not_payload_coverage(repo, version):
    (repo / "pointer").write_text(f"version {version}\noid sha256:{'a' * 64}\nsize 42\n")
    report = scan(repo, commit(repo))
    assert report["outcome"] == "partial" and report["last_complete"] is None
    assert report["excluded"]["lfs"] == 1 and report["scanned"] == 1


def test_sha256_pins_require_full_storage_ids(repo):
    mirror = repo.parent / "sha256"
    mirror.mkdir()
    git(mirror, "init", "-q", "--object-format=sha256")
    (mirror / "first").write_text("good")
    first = commit(mirror)
    (mirror / "second").write_text("good2")
    second = commit(mirror)
    assert scan(mirror, second, "--base", first)["mode"] == "delta"
    full = scan(mirror, second, "--base", first[:40])
    assert full["mode"] == "full" and full["scanned"] == 2
    rejected = scan(mirror, second[:40])
    assert rejected["outcome"] == "error" and rejected["last_complete"] is None


@pytest.mark.parametrize("mode", ["full", "delta", "history"])
def test_subdirectory_cannot_claim_repository_coverage(repo, mode):
    first = commit(repo)
    nested = repo / "nested"
    nested.mkdir()
    (nested / "inside").write_text("new")
    (repo / "outside").write_text("hit")
    second = commit(repo)
    args = {"full": [], "delta": ["--base", first], "history": ["--history"]}[mode]
    # Keep the scanner fixture tools and database available for both paths.
    (repo / "db").symlink_to(repo.parent / "db")
    result = scan(nested, second, *args)
    assert result["outcome"] == "error" and result["last_complete"] is None
    assert result["staged"] == 0
    root = scan(repo, second, *args)
    assert root["findings"] == 1


def test_gitleaks_snapshot_reports_unreviewed_matches(repo):
    (repo / "second").write_text("new")
    result = scan(repo, commit(repo), "--gitleaks")
    assert result["mode"] == "gitleaks" and result["outcome"] == "partial"
    assert result["matches"] == 1 and result["reviewed"] == 0
    assert result["findings"] == 1 and result["scanned"] is None


def test_review_requires_exact_servarr_evidence():
    import runpy

    reviewed = runpy.run_path(str(SCRIPT))["reviewed_match"]
    firmware = "75c1bf1ec81a78a9d06e94bd083a081cfa5e3927f7890d9e8da4410eaa998532"
    image = "4e8a02160f38c889e847654f75daf38fc8c9ab43bce5122f17e245d53b0e5a31"
    span = "private-key 1129 682 1129 798"
    assert reviewed("servarr", firmware, span)
    assert reviewed("servarr", firmware, "private-key 1129 800 1129 900")
    assert reviewed("servarr", image, "generic-api-key 6 35 6 70")
    assert not reviewed("desktop-nixos", firmware, span)
    assert not reviewed("servarr", "0" * 64, span)
    assert not reviewed("servarr", firmware, span.replace("682", "683"))
    assert not reviewed("servarr", firmware, span.replace("private-key", "other"))


def test_review_never_hides_neighboring_findings(tmp_path, monkeypatch):
    import hashlib
    import runpy

    scanner = runpy.run_path(str(SCRIPT))
    summarize = scanner["summarize_matches"]
    blob = b"synthetic fixture"
    (tmp_path / "0").write_bytes(blob)
    monkeypatch.setitem(scanner["COSMO_LINES"], hashlib.sha256(blob).hexdigest(), 5)
    report = {"staged": 1, "repository": "servarr"}
    known = "/snapshot/0 private-key 5 682 5 798\n"
    summarize(report, tmp_path, 10, known)
    assert (report["matches"], report["reviewed"], report["findings"]) == (1, 1, 0)
    summarize(report, tmp_path, 10, known + "/snapshot/0 private-key 5 900 5 999\n")
    assert (report["matches"], report["reviewed"], report["findings"]) == (2, 1, 1)
    (tmp_path / "0").write_bytes(blob + b"!")
    summarize(report, tmp_path, 10, known)
    assert report["reviewed"] == 0 and report["findings"] == 1
    for code, output in [(10, ""), (0, known), (10, "malformed"), (10, known.replace("/0", "/1"))]:
        with pytest.raises(ValueError):
            summarize(report, tmp_path, code, output)


def test_snapshot_review_is_scoped_to_exact_repo_blob_and_span():
    import runpy

    scanner = runpy.run_path(str(SCRIPT))
    reviewed = scanner["reviewed_match"]
    digest = "4bd23d11c25a3f1e1b6a8fbbd7991183476b8f6b5613dc1ab57d0eea6324f570"
    assert reviewed("desktop-nixos", digest, "discord-client-id 106 10 106 53")
    assert reviewed("desktop-nixos", "4853918d05cbeffe28d02bbe8d784c82474366c306a57d29f32e6c30a2f7adf9",
                    "discord-client-id 120 10 120 53")
    assert reviewed("desktop-nixos", "b5ea5cb9c043c0faf37d5ca5afe93650a56385fcdd0714839bf8214ea39ba915",
                    "discord-client-id 126 10 126 53")
    assert reviewed("desktop-nixos", "e79a4d761fce8d39e87d1ba090edd9fbe187d9e3d8b41b0cc7d03c4c4bbdfb06",
                    "discord-client-id 120 10 120 53")
    assert reviewed("homelab-iac", "79105bf2b9d127ad3c22b298511ce403f2ce054dfb457d54f689749fd3409809",
                    "generic-api-key 7 5 7 72")
    for (repo, blob), span in scanner["REVIEWED_SPANS"].items():
        assert reviewed(repo, blob, span)
        assert not reviewed("homelab-gitops", blob, span)
        assert not reviewed(repo, "0" * 64, span)
        assert not reviewed(repo, blob, "other " + span.split(" ", 1)[1])
        assert not reviewed(repo, blob, span + "0")


def test_historical_review_never_applies_to_snapshots(tmp_path):
    import hashlib
    import runpy

    scanner = runpy.run_path(str(SCRIPT))
    matches = scanner.get("HISTORY_SPANS", set())
    assert ("desktop-nixos", "0bb76adb25d3ef2b4ed717601fb0fa3c8de5ead10ee60a083d176f56b4afe59d",
            "discord-client-id 107 10 107 53") in matches
    blob = b"historical test fixture"
    (tmp_path / "0").write_bytes(blob)
    span = "generic-api-key 1 1 1 5"
    matches.add(("servarr", hashlib.sha256(blob).hexdigest(), span))
    report = {"staged": 1, "repository": "servarr", "mode": "history"}

    def check(expected, location=span):
        scanner["summarize_matches"](report, tmp_path, 10, f"/snapshot/0 {location}\n")
        assert (report["matches"], report["reviewed"], report["findings"]) == (1, expected, 1 - expected)

    check(1)
    check(0, span.replace("5", "6"))
    check(0, span.replace("generic-api-key", "other"))
    report["mode"] = "gitleaks"
    check(0)
    report.update(mode="history", repository="homelab-iac")
    check(0)
    report["repository"] = "servarr"
    (tmp_path / "0").write_bytes(blob + b"!")
    check(0)
