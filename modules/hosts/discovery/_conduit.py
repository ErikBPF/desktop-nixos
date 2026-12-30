"""Generate the mobile proxy config in a root-only runtime directory."""
from pathlib import Path
import json
import re
import subprocess


def render(token, env):
    keys = [s.lstrip().partition("=")[2] for s in env.splitlines()
            if s.lstrip().startswith("API_SERVER_KEY=")]
    if (not re.fullmatch(r"[A-Za-z0-9_-]{43}", token) or len(keys) != 1
            or not re.fullmatch(r"[A-Za-z0-9_./+=-]{16,512}", keys[0]) or keys[0] == token):
        raise ValueError("invalid Conduit credentials")
    return f"""
pid /tmp/nginx.pid;
error_log stderr crit;
events {{}}
http {{
    access_log off;
    resolver 127.0.0.11 ipv6=off valid=10s;
    map $request_method:$request_uri $chat {{
        default 0;
        ~^GET:/health$ 1;
        ~^GET:/v1/(models|capabilities)$ 1;
        ~^GET:/v1/responses/[A-Za-z0-9_-]+$ 1;
        ~^GET:/v1/runs/[A-Za-z0-9_-]+(/events)?$ 1;
        ~^POST:/v1/(responses|runs)$ 1;
        ~^POST:/v1/runs/[A-Za-z0-9_-]+/stop$ 1;
    }}
    server {{
        listen 8080;
        client_max_body_size 16m;
        location / {{
            if ($http_authorization != "Bearer {token}") {{ return 401; }}
            if ($chat = 0) {{ return 404; }}
            proxy_pass_request_headers off;
            proxy_set_header Accept $http_accept;
            proxy_set_header Content-Type $http_content_type;
            proxy_set_header Last-Event-ID $http_last_event_id;
            proxy_set_header X-Hermes-Session-Id $http_x_hermes_session_id;
            proxy_set_header X-Hermes-Session-Key $http_x_hermes_session_key;
            set $agent hermes-agent:8642;
            proxy_pass http://$agent;
            proxy_http_version 1.1;
            proxy_set_header Connection "";
            proxy_set_header Authorization "Bearer {keys[0]}";
            proxy_buffering off;
            proxy_read_timeout 10m;
        }}
    }}
}}
"""


def live_config(token):
    # A pending render may not have passed the agent's authorization gate yet.
    raw = subprocess.check_output(
        ["docker", "inspect", "--format", "{{if .State.Running}}{{json .Config.Env}}{{end}}",
         "hermes-agent"], timeout=8, stderr=subprocess.DEVNULL)
    return render(token, "\n".join(line for line in json.loads(raw)
                                    if line.lstrip().startswith("API_SERVER_KEY=")))


if __name__ == "__main__":
    root = Path("/run/vault-agent")
    config = live_config((root / "romozinha-conduit.token").read_text())
    # The non-root container receives just this file via a read-only bind mount.
    dest = Path("/run/romozinha-conduit/nginx.conf")
    dest.write_text(config)
    dest.chmod(0o444)
