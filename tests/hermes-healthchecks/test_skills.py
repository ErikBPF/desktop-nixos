import io
from pathlib import Path
import runpy
import tarfile

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_release_filter():
    tool = ROOT / "scripts/romozina-skills.py"
    assert tool.is_file()
    bundle = runpy.run_path(str(tool))["bundle"]

    def fixture(extra):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as archive:
            for name in ["meta/one/SKILL.md", "research/two/SKILL.md",
                         "development/homelab-repo-ops/SKILL.md", "development/cr-pr/SKILL.md", extra]:
                entry = tarfile.TarInfo("repo/" + name)
                entry.size = 1
                archive.addfile(entry, io.BytesIO(b"x"))
        return data.getvalue()

    result = bundle(fixture("README.md"))
    with tarfile.open(fileobj=io.BytesIO(result)) as archive:
        assert set(archive.getnames()) == {"meta/one/SKILL.md", "research/two/SKILL.md",
                                           "development/homelab-repo-ops/SKILL.md"}
    with pytest.raises(ValueError):
        bundle(fixture("meta/../other/SKILL.md"))


def test_restaging_rejects_permission_drift(tmp_path, monkeypatch):
    import hashlib
    import json
    import shlex
    import subprocess
    import sys

    tool = ROOT / "scripts/romozina-skills.py"
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        for name in ("development/homelab-repo-ops", "research/guide"):
            archive.addfile(tarfile.TarInfo(f"repo/{name}/SKILL.md"))
    payload = runpy.run_path(str(tool))["bundle"](data.getvalue())
    pin = {"rev": "a" * 40, "sha256": hashlib.sha256(payload).hexdigest()}
    run = subprocess.run

    def local(args, **kwargs):
        assert args[0] == "ssh"
        script = shlex.split(args[-1])[-1].replace("/var/lib/romozina-skills", str(tmp_path))
        script = script.replace("export PATH=/run/current-system/sw/bin", "")
        run(["bash", "-c", script], **kwargs)

    monkeypatch.setattr(sys, "argv", [str(tool), "127.0.0.1"])
    monkeypatch.setattr(subprocess, "check_output", lambda args: data.getvalue())
    monkeypatch.setattr(subprocess, "run", local)
    monkeypatch.setattr(Path, "read_text", lambda self: json.dumps(pin))
    for _ in range(2):
        runpy.run_path(str(tool), run_name="__main__")
    (tmp_path / pin["rev"] / "research/guide/SKILL.md").chmod(0o600)
    with pytest.raises(subprocess.CalledProcessError):
        runpy.run_path(str(tool), run_name="__main__")
