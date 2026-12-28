"""Exercise approval and publication with a fake writer and GitHub."""
import base64
from pathlib import Path
import runpy
import tempfile
import os
import pty
import select

import yaml

root = Path(__file__).resolve().parents[1]
name = "Publish one approved reader change"
assert (root / "scripts/reader-rotation.feature").read_text().count("Scenario: " + name) == 1
path = root / "scripts/reader-rotation-pr.py"
assert path.exists(), "Missing approval-gated reader PR command"
app = runpy.run_path(str(path))
alias = "harbor-kepler"
field = "openbao_harbor_reader_kepler_secret_id"


def exercise(case):
    with tempfile.TemporaryDirectory() as d:
        store = Path(d) / "secrets.yaml"
        original = {field: "ENC[AES256_GCM,old,type:str]", "other": "unchanged",
                    "sops": {"mac": "before", "lastmodified": "before"}}
        store.write_text(yaml.safe_dump(original))
        events = []

        def approve(_):
            if case == "advanced":
                events.append("advanced")
            return case != "deny"

        def prepare(reader):
            assert case not in ("existing", "crlf", "during-blob"), "attempted issuance despite " + case
            assert reader == alias
            events.append("issue")
            after = original.copy()
            after[field] = "plaintext" if case == "plain" else "ENC[AES256_GCM,data:bmV3,iv:YWJj,tag:YWJj,type:str]"
            if case == "extra":
                after["other"] = "unexpected"
            store.write_text(yaml.safe_dump(after) + ("# plaintext\n" if case == "comment" else ""))

        def github(endpoint, payload=None):
            if endpoint == "git/ref/heads/main":
                advanced = (case == "stale" or "advanced" in events
                            or (case == "late" and "issue" in events)
                            or (case == "during-upload" and "upload" in events))
                return {"object": {"sha": "different" if advanced else "abc"}}
            if endpoint == "":
                return {"permissions": {"push": case != "readonly"}}
            if endpoint == "git/matching-refs/heads/rotate/harbor-kepler-abc":
                return [{"ref": "refs/heads/rotate/harbor-kepler-abc"}] if case == "existing" else []
            if endpoint == "contents/secrets/sops/secrets.yaml?ref=abc":
                if case == "during-blob":
                    events.append("advanced")
                blob = store.read_bytes()
                if case == "crlf":
                    blob = blob.replace(b"\n", b"\r\n")
                return {"sha": "approved-blob", "content": base64.b64encode(blob).decode()}
            if endpoint.startswith("contents/"):
                assert endpoint == "contents/secrets/sops/secrets.yaml"
                assert base64.b64decode(payload["content"]) == store.read_bytes()
                assert payload["sha"] == "approved-blob"
                events.append("upload")
                if case == "failure":
                    raise RuntimeError
            elif endpoint == "git/refs":
                assert payload["sha"] == "abc"
                events.append("branch")
            else:
                assert endpoint == "pulls" and payload["base"] == "main"
                events.append("pr")
                return {"html_url": "test-url"}

        try:
            result = app["rotate"](alias, store, "abc", approve, prepare, github)
        except (ValueError, RuntimeError):
            assert case != "ok"
        else:
            assert case == "ok" and result == "test-url"
        assert events == {
            "ok": ["issue", "branch", "upload", "pr"],
            "failure": ["issue", "branch", "upload"],
            "plain": ["issue"],
            "comment": ["issue"],
            "advanced": ["advanced"],
            "late": ["issue"],
            "during-blob": ["advanced"],
            "during-upload": ["issue", "branch", "upload"],
            "extra": ["issue"],
        }.get(case, []), (case, events)


for case in ("during-blob", "during-upload", "existing", "crlf", "deny", "stale", "advanced", "late", "comment", "readonly", "extra", "plain", "failure", "ok"):
    exercise(case)
# Exercise the actual controlling terminal independently from the issuer pipe.
pid, terminal = pty.fork()
if pid == 0:
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    os._exit(0 if app["approve"](alias) else 1)
try:
    assert select.select([terminal], [], [], 5)[0]
    assert alias.encode() in os.read(terminal, 1024)
    os.write(terminal, (alias + "\n").encode())
    assert os.waitpid(pid, 0)[1] == 0
finally:
    os.close(terminal)
print("PASS:", name)
