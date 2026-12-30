import runpy
from pathlib import Path

import pytest

HOST = Path(__file__).resolve().parents[2] / "modules/hosts/discovery"


def test_mobile_credentials_are_separate():
    script = HOST / "_romozina.py"
    assert script.exists()
    render = runpy.run_path(str(script))["render"]
    token = "T" * 43
    upstream = "H" * 32
    env = f"OTHER=private\nAPI_SERVER_KEY={upstream}\n"
    conf = render(token, env)
    assert "private" not in conf
    assert f'proxy_set_header Authorization "Bearer {upstream}"' in conf
    assert f'if ($http_authorization != "Bearer {token}")' in conf
    for bad in ("", "abc", token + "\n", "!" * 43):
        with pytest.raises(ValueError):
            render(bad, env)
    for bad in ("", env + env, env + " API_SERVER_KEY=another", "API_SERVER_KEY=" + token,
                'API_SERVER_KEY=bad";', "API_SERVER_KEY="):
        with pytest.raises(ValueError):
            render(token, bad)


def test_reject_spoofed_tailnet_source():
    script = (HOST / "_preserve-ingress-source.sh").read_text()
    assert "! -i tailscale0 -s 100.64.0.0/10" in script
    assert "-d \"$address\" -p tcp --dport 443 -j DROP" in script


def test_conduit_responses_discovery():
    import re

    render = runpy.run_path(str(HOST / "_romozina.py"))["render"]
    config = render("T" * 43, "API_SERVER_KEY=" + "X" * 32)
    routes = re.findall(r"~(\S+) 1;", config)
    for endpoint in ("capabilities", "toolsets", "models"):
        assert any(re.fullmatch(route, f"GET:/v1/{endpoint}") for route in routes), endpoint
    for denied in ("POST:/v1/toolsets", "GET:/v1/toolsets?all=1", "GET:/v1/toolsets/"):
        assert not any(re.fullmatch(route, denied) for route in routes)


def test_exchange_restricts_internal_clients():
    render = runpy.run_path(str(HOST / "_romozina.py"))["render"]
    config = render("T" * 43, "API_SERVER_KEY=" + "X" * 32)
    assert "map $request_method:$request_uri $chat" in config
    assert 'if ($chat = 0) { return 404; }' in config
    assert "proxy_pass_request_headers off;" in config
    for header in ("Accept", "Content-Type", "Last-Event-ID", "X-Hermes-Session-Id", "X-Hermes-Session-Key"):
        assert f"proxy_set_header {header} $http_{header.lower().replace('-', '_')};" in config


def test_phone_revocation_uses_live_key_during_failed_reconciliation(monkeypatch):
    import json
    import subprocess

    calls = []
    active = "A" * 32

    def inspect(command, **kwargs):
        calls.append(command)
        return json.dumps(["API_SERVER_KEY=" + active, "OTHER=private"])

    monkeypatch.setattr(subprocess, "check_output", inspect)
    config = runpy.run_path(str(HOST / "_romozina.py"))["live_config"]
    before = config("T" * 43)
    revoked = config("R" * 43)
    assert "T" * 43 in before and "T" * 43 not in revoked
    assert "R" * 43 in revoked and active in revoked
    active = "B" * 32
    assert active in config("R" * 43)
    assert all(cmd[-1] == "hermes-agent" and "inspect" in cmd for cmd in calls)
    unit = (HOST / "_conduit.nix").read_text()
    assert "docker-hermes-agent.serviceConfig.ExecStartPost" in unit
    assert "romozina-credential.service" not in unit


def test_recovery_starts_inactive_gateway():
    unit = (HOST / "_conduit.nix").read_text()
    assert "systemctl --no-block restart docker-romozinha-conduit.service" in unit
    assert "docker-hermes-agent.serviceConfig.ExecStartPost = lib.mkAfter [refresh]" in unit


def test_no_mobile_bearer_access_from_docker_bridge():
    import re

    render = runpy.run_path(str(HOST / "_romozina.py"))["render"]
    config = render("T" * 43, "API_SERVER_KEY=" + "X" * 32)
    assert re.findall(r"listen (.*?);", config) == ["unix:/run/mobile/chat.sock"]
    unit = (HOST / "_conduit.nix").read_text()
    assert "/config/swag/romozinha-socket" in unit
    assert '"${socketDir}:/run/mobile:rw"' in unit
    assert 'User = "1000:1000";' in unit
    assert 'ports =' not in unit


def test_only_stale_owned_socket_can_be_removed(tmp_path, monkeypatch):
    import socket

    monkeypatch.chdir(tmp_path)
    node = Path("chat.sock")
    with socket.socket(socket.AF_UNIX) as active:
        active.bind(str(node))
        active.listen()
        prepare = runpy.run_path(str(HOST / "_romozina.py"))["prepare_socket"]
        with pytest.raises(ValueError):
            prepare(tmp_path)
        assert node.is_socket()
    prepare(tmp_path)
    assert not node.exists()
    node.write_text("preserve")
    with pytest.raises(ValueError):
        prepare(tmp_path)
    assert node.read_text() == "preserve"
    node.unlink()
    node.symlink_to("missing")
    with pytest.raises(ValueError):
        prepare(tmp_path)
    assert node.is_symlink()


def test_missed_rotation_is_repaired_without_authorizing_hermes(tmp_path):
    guard = runpy.run_path(str(HOST / "_romozina.py"))
    token = tmp_path / "device"
    active = tmp_path / "config"
    env = "API_SERVER_KEY=" + "A" * 32
    token.write_text("T" * 43)
    active.write_text(guard["render"](token.read_text(), env))
    check = guard["phone_matches"]
    assert check(token, active)
    # No path watcher ran while the render was replaced.
    token.write_text("R" * 43)
    assert not check(token, active)
    active.write_text(guard["render"](token.read_text(), env))
    assert check(token, active)
    token.write_text("")
    assert not check(token, active)
    token.unlink()
    assert not check(token, active)
    unit = (HOST / "_conduit.nix").read_text()
    assert "systemd.timers.romozinha-conduit-refresh" in unit
    assert "ExecCondition" in unit and "phone-current" in unit


def test_conduit_schedule_routes():
    import re

    render = runpy.run_path(str(HOST / "_romozina.py"))["render"]
    config = render("T" * 43, "API_SERVER_KEY=" + "X" * 32)
    rules = re.findall(r'^\s*"?~(\^\S+\$)"? 1;', config, re.MULTILINE)
    job = "/api/jobs/abcdef123456"
    for allowed in (
        "GET:/api/jobs?include_disabled=true", "POST:/api/jobs",
        "PATCH:" + job, "DELETE:" + job,
        *(f"POST:{job}/{action}" for action in ("pause", "resume", "run")),
    ):
        assert any(re.fullmatch(rule, allowed) for rule in rules), allowed
    for denied in (
        "GET:/api/jobs", "GET:/api/jobs?include_disabled=true&extra=1",
        "GET:/api/jobsXinclude_disabled=true", "POST:/api/jobs?run=true",
        "DELETE:/api/jobs", "DELETE:/api/jobs/name", "DELETE:" + job + "0",
        "PATCH:" + job + "?x", "POST:" + job + "/%72un", "GET:" + job + "/run",
        "POST:" + job + "/run/", "POST:" + job + "/unknown",
    ):
        assert not any(re.fullmatch(rule, denied) for rule in rules), denied
