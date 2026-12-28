"""Test the Discovery observer with disposable log segments and no privilege."""

import json
import os
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

script = Path(__file__).resolve().parents[1] / "scripts/openbao-audit-observation.sh"
now = datetime.now(UTC)


def event(kind="response", age=20, **extra):
    return (
        json.dumps(
            {
                "time": (now - timedelta(seconds=age))
                .isoformat()
                .replace("+00:00", "Z"),
                "type": kind,
                "request": {"operation": "update", "path": "sys/policies/acl/private"},
                **extra,
            }
        )
        + "\n"
    )


with tempfile.TemporaryDirectory() as tmp:
    # Substitute both the fixed path and sudo in this disposable script only.
    root = Path(tmp)
    audit = root / "audit.json"
    old = root / "audit.json.1"
    local = script.read_text().replace("/var/log/openbao/audit.json", str(audit))
    fake = root / "sudo"
    fake.write_text('#!/bin/sh\nshift\nexec "$@"\n')
    fake.chmod(0o700)

    def observe(success=True, **env):
        result = subprocess.run(
            ["bash", "-s"],
            check=False,
            input=local,
            text=True,
            capture_output=True,
            env={**env, "PATH": tmp + ":" + os.environ["PATH"]},
        )
        assert "private" not in result.stderr + result.stdout
        assert (result.returncode == 0) == success, result.stderr
        if success:
            return json.loads(result.stdout)
        assert not result.stdout

    old.write_text(event(age=3800) + event(error="permission denied"))
    audit.write_text(
        event("request")
        + event()
        + event(error="private")
        + event(request={"path": "private", "operation": "read"})
    )
    old.chmod(0o600)
    audit.chmod(0o600)
    assert observe(AUDIT_WINDOW_END=str(int(now.timestamp()) - 30))["responses"] == 0
    counts = observe()
    assert abs(counts.pop("window_end_seconds") - now.timestamp()) < 60
    quiet = {
        "successful_responses": 0,
        "without_estimate": 0,
        "earliest_review_seconds": None,
    }
    assert counts.pop("approle_issuance", None) == quiet
    assert counts == {"responses": 4, "denied": 1, "policy_changes": 1, "errors": 2}
    for invalid in (False, None, True, 0, [], {}):
        old.write_text(event(age=3800))
        audit.write_text(event(error=invalid))
        observe(False)
        old.write_text(event(age=3800, error=invalid))
        audit.write_text("")
        observe(False)
    old.write_text(event(age=3800))
    audit.write_text(event(error="") + event())
    assert observe()["policy_changes"] == 2

    def issue(kind, age, key, ttl=None, **extra):
        return event(
            kind,
            age,
            request={
                "operation": "update",
                "path": "auth/approle/role/private/secret-id",
                "id": key,
            },
            response={"data": {"secret_id_ttl": ttl, "secret_id": "private"}},
            **extra,
        )

    old.write_text(event(age=3800) + issue("request", 3601, "private-a"))
    audit.write_text(
        issue("response", 3500, "private-a", 864000)
        + issue("request", 3000, "private-b")
        + issue("response", 2999, "private-b", 0)
        + issue("response", 50, "private-missing", 600)
        + issue("response", 30, "private-failed", 600, error="private")
        + issue("request", 25, "private-c")
        + issue("response", 22, "private-c", "private")
    )
    observed = observe()["approle_issuance"]
    assert observed == {
        "successful_responses": 4,
        "without_estimate": 3,
        "earliest_review_seconds": int(now.timestamp()) - 3601 + 3 * 86400,
    }
    audit.write_text(
        issue("request", 20, "private-d") + issue("response", 10, "private-d", 600)
    )
    assert (
        observe()["approle_issuance"]["earliest_review_seconds"]
        == int(now.timestamp()) - 20
    )
    custom = issue("request", 40, "private-e") + issue(
        "response", 30, "private-e", 1800
    )
    audit.write_text(custom.replace("/secret-id", "/custom-secret-id"))
    assert (
        observe()["approle_issuance"]["earliest_review_seconds"]
        == int(now.timestamp()) - 40
    )
    audit.write_text(custom.replace("/secret-id", "/secret-id/lookup"))
    assert observe()["approle_issuance"] == quiet
    audit.write_text(event(request={}))
    observe(False)
    audit.write_text("malformed private\n")
    observe(False)
    audit.write_text("")
    for invalid in (
        "2026-02-31T00:00:00Z",
        "2025-02-29T00:00:00.1Z",
        "2024-02-29T00:00:60Z",
        "2024-02-29T00:00:00.1234567890Z",
        "2024-02-29T00:00:00Z\\n",
        "2024-02-29T00:00:00+01:00",
        None,
    ):
        old.write_text(event(time=invalid))
        observe(False)
    for fraction in ("", ".1", ".123456789"):
        old.write_text(event(time=f"2024-02-29T00:00:00{fraction}Z"))
        assert observe()["responses"] == 0
    for field in ("operation", "path"):
        old.write_text(
            event(
                age=3800, request={"operation": "read", "path": "private", field: " "}
            )
        )
        observe(False)
    prior = json.loads(event(age=3800))
    old.write_text(json.dumps({"time": prior["time"]}) + "\n")
    observe(False)
    for kind in ("request", "response"):
        old.write_text(event(kind, age=3800, request={}))
        observe(False)
    old.write_text(event(age=3800))
    silent = observe()
    assert silent["denied"] is None
    assert all(value is None for value in silent["approle_issuance"].values())
    old.write_text(event())
    observe(False)
    old.write_text(event(age=3800))
    audit.write_text(event())
    fake.write_text(
        '#!/bin/sh\nshift\n"$@" || exit 1\nif [ "$1" = cat ]; then mv "$3" "$3.prev"; cp -p "$3.prev" "$3"; fi\n'
    )
    observe(False)
    fake.write_text('#!/bin/sh\nshift\nexec "$@"\n')
    audit.chmod(0o644)
    observe(False)
    audit.unlink()
    audit.symlink_to(old)
    observe(False)
