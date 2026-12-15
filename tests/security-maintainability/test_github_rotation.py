"""Exercise rotation and verification with isolated homes and no network."""
import json
import os
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts/rotate-erik-github-token.sh"
WORK = "erikbogado-nstech"
PERSONAL = "ErikBPF"


@pytest.fixture
def rotate(tmp_path):
    for name, code in {
        "curl": """
case "$*" in *fixture*) exit 70 ;; esac
case "$*" in
  *"/repos/nstechhub/dataplatform-arrow"*)
    test "$(cat)" = "Authorization: token fixture" || exit 74
    echo "$REPO_STATUS"
    exit 0 ;;
esac
while [ "$#" -gt 0 ]; do
  if [ "$1" = -D ]; then
    if [ "$2" = - ]; then echo "X-OAuth-Scopes: $SCOPES"; exit 0; fi
    printf 'X-OAuth-Scopes: %s\\r\\n' "$SCOPES" > "$2"
  fi
  shift
done
printf '{"login":"%s"}' "$LOGIN"
""",
        "gh": """
case "$*" in *fixture*) exit 70 ;; esac
echo "$*" >> "$HOME/calls"
case "$*" in
  "auth token "*"--user $LOGIN"*)
    test "$GH_CONFIG_DIR" = "$HOME/.config/gh" && test -z "$GH_TOKEN$GITHUB_TOKEN" || exit 71
    echo "$RENDERED" ;;
  "auth token "*)
    test "$GH_CONFIG_DIR" = "$HOME/.config/gh-$ACCOUNT" && test -z "$GH_TOKEN$GITHUB_TOKEN" || exit 74
    test -n "$PROJECT" || exit 75
    echo "$PROJECT" ;;
  "api "*) test "$GH_TOKEN" = "$RENDERED" || exit 72; echo "$LOGIN" ;;
  *) exit 73 ;;
esac
""",
    }.items():
        path = tmp_path / name
        path.write_text("#!/bin/sh\nset -e\n" + code)
        path.chmod(0o700)

    def run(*args, login=WORK, scopes="repo, workflow", rendered="fixture", project="fixture", repo_status="200"):
        result = subprocess.run(
            ["bash", SCRIPT, *args], cwd=tmp_path, capture_output=True, text=True,
            env=dict(PATH=f"{tmp_path}:{os.environ['PATH']}", HOME=str(tmp_path),
                     XDG_RUNTIME_DIR=str(tmp_path), LOGIN=login, SCOPES=scopes, REPO_STATUS=repo_status,
                     GH_TOKEN="ambient", GITHUB_TOKEN="ambient", RENDERED=rendered,
                     PROJECT=project, ACCOUNT="personal" if login == PERSONAL else "work"),
        )
        assert "fixture" not in result.stdout + result.stderr
        return result
    return run


def handoff(tmp_path, value="fixture"):
    path = tmp_path / "erik-github-token.secrets.json"
    path.write_text(value)
    path.chmod(0o600)
    return path


def test_rejects_wrong_account_and_multiline_input(tmp_path, rotate):
    handoff(tmp_path)
    assert rotate(login=PERSONAL).returncode != 0
    handoff(tmp_path, "fixture\nextra")
    assert rotate().returncode != 0


def test_separate_pending_rotations_and_failure_cleanup(tmp_path, rotate):
    handoff(tmp_path)
    first = rotate(login=WORK.upper())
    assert first.returncode == 0
    pending = next(tmp_path.glob("erik-github-token.work.*"))
    assert pending.stat().st_mode & 0o777 == 0o600
    assert f"work=@{pending}" in first.stdout
    handoff(tmp_path, json.dumps({"token": "fixture2"}))
    second = rotate("personal", login=PERSONAL)
    assert second.returncode == 0
    assert f"personal=@{pending}" not in second.stdout
    before = set(tmp_path.iterdir())
    for login, scopes in [(PERSONAL, "workflow"), ("", "workflow"), (WORK, "repo"), (WORK, "")]:
        failure = rotate(login=login, scopes=scopes)
        assert failure.returncode != 0 and "bao kv patch" not in failure.stdout
        assert set(tmp_path.iterdir()) == before
        assert pending.read_text() == "fixture"


@pytest.mark.parametrize("field,login", [("personal", PERSONAL), ("work", WORK)])
def test_verify_exact_render_and_identity(tmp_path, rotate, field, login):
    handoff(tmp_path)
    result = rotate(field, login=login)
    assert result.returncode == 0
    pending = next(tmp_path.glob(f"erik-github-token.{field}.*"))
    verify = ("--verify", field, pending)
    assert rotate(*verify, login=login, rendered="stale").returncode != 0
    for incomplete in ("stale", ""):
        assert rotate(*verify, login=login, project=incomplete).returncode != 0
    assert "api user" not in (tmp_path / "calls").read_text()
    assert rotate(*verify, login=login).returncode == 0
    calls = (tmp_path / "calls").read_text()
    assert "api user" in calls
    assert ("repos/nstechhub/dataplatform-arrow" in calls) == (field == "work")

@pytest.mark.parametrize("status", ["301", "403", "404"])
def test_work_access_required_before_patch(tmp_path, rotate, status):
    handoff(tmp_path)
    before = set(tmp_path.iterdir())
    result = rotate(repo_status=status)
    assert result.returncode != 0 and "bao kv patch" not in result.stdout
    assert set(tmp_path.iterdir()) == before
    assert rotate("personal", login=PERSONAL, repo_status=status).returncode == 0
