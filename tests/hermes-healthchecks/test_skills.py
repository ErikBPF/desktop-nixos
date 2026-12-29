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
