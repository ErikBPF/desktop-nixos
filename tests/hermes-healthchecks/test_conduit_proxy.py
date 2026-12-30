import runpy
from pathlib import Path

import pytest

HOST = Path(__file__).resolve().parents[2] / "modules/hosts/discovery"


def test_mobile_credentials_are_separate():
    script = HOST / "_conduit.py"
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


def test_exchange_restricts_internal_clients():
    render = runpy.run_path(str(HOST / "_conduit.py"))["render"]
    config = render("T" * 43, "API_SERVER_KEY=" + "X" * 32)
    assert "map $request_method:$request_uri $chat" in config
    assert 'if ($chat = 0) { return 404; }' in config
    assert "proxy_pass_request_headers off;" in config
    for header in ("Accept", "Content-Type", "Last-Event-ID", "X-Hermes-Session-Id", "X-Hermes-Session-Key"):
        assert f"proxy_set_header {header} $http_{header.lower().replace('-', '_')};" in config
