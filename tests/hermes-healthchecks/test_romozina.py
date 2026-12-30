import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOST = ROOT / "modules/hosts/discovery"
KEY = "synthetic"
MODEL = "qwen4-basalt"


def test_declarative_reconciliation():
    vault = (HOST / "_vault-agent.nix").read_text()
    agent = (HOST / "hermes-oci.nix").read_text()
    assert "stopIfChanged = false;" in vault
    assert "romozina-credential" in agent
    assert "hermes-agent-healthcheck.serviceConfig.ExecStartPost" in agent
    assert 'romozinaGuard} ready' in agent
    assert "romozina-skills/" in agent and "/opt/skills-development:ro" in agent


@pytest.fixture
def guard():
    file = HOST / "_romozina.py"
    assert file.is_file()
    spec = importlib.util.spec_from_file_location("romozina", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_reject_stale_render(guard):
    for text in ("", "OPENAI_API_KEY=", "OPENAI_API_KEY=a\nOPENAI_API_KEY=b",
                 "OPENAI_API_KEY=a\n  OPENAI_API_KEY=b",
                 "OPENAI_API_KEY=a\nOPENCODE_GO_API_KEY=old"):
        with pytest.raises(ValueError):
            guard.parse_key(text.splitlines())
    assert guard.parse_key(["OTHER=a", "OPENAI_API_KEY=abc="]) == "abc="


def test_check_scope(guard, monkeypatch):
    info = {"key_alias": guard.ALIAS, "models": [MODEL], "blocked": False}
    models = [{"id": MODEL}]
    monkeypatch.setattr(guard, "request", lambda path, key: {"/key/info": {"info": info}, "/v1/models": {"data": models}}[path])
    guard.authorize(KEY)
    for field, bad in (("key_alias", "shared"), ("models", [MODEL, "other"]), ("blocked", True)):
        old = info[field]
        info[field] = bad
        with pytest.raises(ValueError):
            guard.authorize(KEY)
        info[field] = old
    models.append({"id": "other"})
    with pytest.raises(ValueError):
        guard.authorize(KEY)


def test_rotation(guard, monkeypatch):
    restart = Mock()
    monkeypatch.setattr(guard, "restart", restart)
    monkeypatch.setattr(guard, "running_keys", lambda: (KEY, "server"))
    monkeypatch.setattr(guard, "authorize", lambda key: None)
    guard.check("reconcile", (KEY, "server"))
    restart.assert_not_called()
    guard.check("reconcile", ("new", "server"))
    restart.assert_called_once_with()
    restart.reset_mock()
    monkeypatch.setattr(guard, "authorize", Mock(side_effect=ValueError))
    with pytest.raises(ValueError):
        guard.check("reconcile", ("invalid", "server"))
    restart.assert_not_called()


def test_gateway(guard):
    state = {"gateway_state": "running", "platforms": {p: {"state": "connected"} for p in ("telegram", "discord")}}
    guard.gateway(state, 1, MODEL)
    for age, model in ((121, MODEL), (-1, MODEL), (1, "cloud")):
        with pytest.raises(ValueError):
            guard.gateway(state, age, model)
    for p in state["platforms"].values():
        p["state"] = "offline"
        with pytest.raises(ValueError):
            guard.gateway(state, 1, MODEL)
        p["state"] = "connected"


def test_active_vault_config(guard):
    expected = "bao agent -config=/nix/store/current"
    guard.verify_config(expected, b"bao\0agent\0-config=/nix/store/current\0")
    with pytest.raises(ValueError):
        guard.verify_config(expected, b"bao\0agent\0-config=/nix/store/stale\0")


def test_api_rotation_reconciles_only_when_server_changes(guard, monkeypatch):
    import json
    restart = Mock()
    monkeypatch.setattr(guard, "restart", restart)
    monkeypatch.setattr(guard, "authorize", lambda key: None)
    env = ["OPENAI_API_KEY=synthetic", "API_SERVER_KEY=existing-server-key"]
    monkeypatch.setattr(guard, "docker", lambda *args: json.dumps(env))
    guard.check("reconcile", guard.credentials(env + ["ROMOZINHA_CONDUIT_TOKEN=mobile-only"]))
    restart.assert_not_called()
    guard.check("reconcile", guard.credentials([env[0], "API_SERVER_KEY=replaced-server-key"]))
    restart.assert_called_once_with()
    for bad in (env[:1], env + [env[1]], env + [" API_SERVER_KEY=bad"]):
        with pytest.raises(ValueError):
            guard.credentials(bad)


def test_bad_api_render_never_restarts_hermes(guard, monkeypatch):
    restart = Mock()
    monkeypatch.setattr(guard, "restart", restart)
    monkeypatch.setattr(guard, "authorize", lambda key: None)
    monkeypatch.setattr(guard, "running_keys", lambda: (KEY, "A" * 32))
    for bad in ("short", "B" * 31 + "$", "C" * 513):
        with pytest.raises(ValueError):
            guard.check("reconcile", guard.credentials(["OPENAI_API_KEY=" + KEY, "API_SERVER_KEY=" + bad]))
    restart.assert_not_called()


@pytest.mark.parametrize("recovers", [True, False])
def test_gateway_startup_is_bounded(guard, monkeypatch, recovers):
    keys = ("model", "server")
    monkeypatch.setattr(guard, "authorize", Mock())
    monkeypatch.setattr(guard, "running_keys", lambda: keys)
    monkeypatch.setattr(guard, "verify_runtime", Mock())
    sleep = Mock()
    monkeypatch.setattr(guard.time, "sleep", sleep)
    ready = '[{"gateway_state":"running","platforms":{"discord":{"state":"connected"},"telegram":{"state":"connected"}}},1,"qwen4-basalt"]'
    starting = ready.replace('"connected"', '"connecting"')
    probe = Mock(side_effect=[starting, ready] if recovers else [starting] * 7)
    monkeypatch.setattr(guard, "docker", probe)
    if recovers:
        guard.check("health", keys)
        sleep.assert_called_once_with(3)
    else:
        with pytest.raises(ValueError):
            guard.check("health", keys)
        assert sleep.call_count == 6
        assert probe.call_count == 7
