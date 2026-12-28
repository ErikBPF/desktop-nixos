"""No network or operator credentials. Only disposable fixtures."""

import datetime as dt
from contextlib import nullcontext
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = "svc-homelab-iac-authentik-config-manager"
BASE = ACCOUNT + "-api-token"


def test_occupied_slot(monkeypatch, capsys):
    account = NS(type="service_account", is_superuser=False, is_active=True)
    original = NS(
        key="original",
        user=account,
        intent="api",
        expiring=True,
        expires=dt.datetime.now(dt.timezone.utc),
    )
    slots = {BASE: original}

    class Tokens:
        def including_expired(self):
            return self

        def filter(self, identifier):
            return NS(first=lambda: slots.get(identifier))

        def create(self, identifier, **data):
            assert identifier not in slots
            assert data["user"] is account and data["expiring"]
            slots[identifier] = NS(**data)
            return slots[identifier]

    users = NS(get=lambda username: account if username == ACCOUNT else None)
    users.select_for_update = lambda: users
    monkeypatch.setitem(
        sys.modules, "django.db", NS(transaction=NS(atomic=nullcontext))
    )
    models = NS(
        Token=NS(objects=Tokens()),
        TokenIntents=NS(INTENT_API="api"),
        User=NS(objects=users),
        default_token_key=lambda: "synthetic",
    )
    monkeypatch.setitem(sys.modules, "authentik.core.models", models)
    monkeypatch.setitem(
        sys.modules,
        "django.utils.timezone",
        NS(now=lambda: dt.datetime.now(dt.timezone.utc)),
    )
    monkeypatch.setenv("AUTHENTIK_TOKEN_ACTION", "rotate-iac")
    script = str(ROOT / "scripts/authentik-admin-token.py")
    with pytest.raises(ValueError):
        runpy.run_path(script)
    assert len(slots) == 1
    original.expires += dt.timedelta(days=5)
    account.is_active = False
    with pytest.raises(ValueError):
        runpy.run_path(script)
    account.is_active = True
    runpy.run_path(script)
    assert original.key == "original"
    assert len(slots) == 2
    assert json.loads(capsys.readouterr().out.split("=", 1)[1])["token"] == "synthetic"
    with pytest.raises(ValueError):
        runpy.run_path(script)
    assert len(slots) == 2 and original.key == "original"
    del slots[BASE]
    runpy.run_path(script)
    assert len(slots) == 2 and BASE in slots


@pytest.mark.parametrize("selective", [True, False])
def test_encrypted_candidate(tmp_path, selective):
    store = tmp_path / "test.yaml"
    key = tmp_path / "age-key"
    env = {k: v for k, v in os.environ.items() if not k.startswith("SOPS_")}
    env.update(
        HOME=str(tmp_path),
        SOPS_AGE_KEY_FILE=str(key),
        AUTHENTIK_SOPS_FILE=str(store),
        PATH=str(tmp_path) + ":" + env["PATH"],
    )

    def run(*args, data=None):
        return subprocess.run(
            args, cwd=tmp_path, env=env, input=data, capture_output=True, check=True
        ).stdout

    run("age-keygen", "-o", key)
    recipient = run("age-keygen", "-y", key).strip()
    store.write_bytes(
        run(
            "sops",
            "encrypt",
            *(["--encrypted-regex", "^other$"] if selective else []),
            "--age",
            recipient,
            "--filename-override",
            "test.yaml",
            data=b"authentik_iac_token: synthetic-existing-reader-key-0123456789\nother: retained\n",
        )
    )
    previous = store.read_bytes()
    candidate = "synthetic" * 5
    curl = tmp_path / "curl"
    curl.write_text("""#!/usr/bin/env bash
[[ "$*" != *synthetic* ]] || exit 1
read -r header
[[ $header == "Authorization: Bearer synthetic"* ]] || exit 1
echo '{"user":{"username":"svc-homelab-iac-authentik-config-manager"}}'
""")
    curl.chmod(0o700)
    kubectl = tmp_path / "kubectl"
    kubectl.write_text(
        "#!/usr/bin/env bash\ntouch invoked\necho '"
        + "AUTHENTIK_IAC_TOKEN="
        + json.dumps({"token": candidate})
        + "'\nexit ${FAIL:-0}\n"
    )
    kubectl.chmod(0o700)
    env["FAIL"] = "1"
    script = ROOT / "scripts/rotate-authentik-iac-token.sh"
    with pytest.raises(subprocess.CalledProcessError) as err:
        run("bash", script)
    assert candidate.encode() not in err.value.stdout + err.value.stderr
    assert store.read_bytes() == previous
    if selective:
        assert not (tmp_path / "invoked").exists()
        return
    assert (tmp_path / "invoked").exists()
    del env["FAIL"]
    output = run("bash", script)
    assert candidate.encode() not in output + store.read_bytes()
    assert json.loads(run("sops", "decrypt", "--output-type", "json", store)) == {
        "authentik_iac_token": candidate,
        "other": "retained",
    }
    assert previous.splitlines()[1] == store.read_bytes().splitlines()[1]
