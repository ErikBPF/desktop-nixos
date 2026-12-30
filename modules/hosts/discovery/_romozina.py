"""Readiness, rotation and liveness checks. Never report credentials or responses."""
import errno
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import sys
import time
import urllib.request

ALIAS = "svc-homelab-iac-romozina-model-inference"
MODEL = "qwen4-basalt"
ENV = Path("/run/vault-agent/hermes-agent.env")


def require(condition):
    if not condition:
        raise ValueError("check failed")


def parse_key(lines, name="OPENAI_API_KEY"):
    require(not any(s != s.lstrip() and s.lstrip().partition("=")[0] == name
                    for s in lines))
    keys = [s.partition("=")[2] for s in lines if s.startswith(name + "=")]
    require(len(keys) == 1 and keys[0] and keys[0].isascii() and not any(c.isspace() for c in keys[0]))
    require(not any(s.lstrip().startswith("OPENCODE_GO_API_KEY=") for s in lines))
    return keys[0]


def server_key(lines):
    key = parse_key(lines, "API_SERVER_KEY")
    require(re.fullmatch(r"[A-Za-z0-9_./+=~-]{16,512}", key))
    return key


def credentials(lines):
    return parse_key(lines), server_key(lines)


def rendered_keys():
    with os.fdopen(os.open(ENV, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        st = os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o400 and st.st_uid == 0)
        return credentials(f.read().splitlines())


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("redirect refused")


def request(path, key):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    req = urllib.request.Request("http://127.0.0.1:4000" + path,
                                 headers={"Authorization": "Bearer " + key})
    with opener.open(req, timeout=4) as response:
        return json.load(response)


def authorize(key):
    info = request("/key/info", key)["info"]
    require(info["key_alias"] == ALIAS and not info.get("blocked") and info["models"] == [MODEL])
    require({item["id"] for item in request("/v1/models", key)["data"]} == {MODEL})


def docker(*args):
    return subprocess.check_output(["docker", *args], timeout=8, stderr=subprocess.DEVNULL)


def running_keys():
    env = docker("inspect", "--format", "{{json .Config.Env}}", "hermes-agent")
    return credentials(json.loads(env))


def restart():
    subprocess.run(["systemctl", "--no-block", "try-restart", "docker-hermes-agent.service"], check=True)


def gateway(state, age, model):
    require(model == MODEL and state["gateway_state"] == "running" and 0 <= age < 120)
    for platform in ("discord", "telegram"):
        require(state["platforms"][platform]["state"] == "connected")


def verify_config(expected, cmdline):
    require(cmdline.rstrip(b"\0").split(b"\0") == expected.encode().split())


def verify_runtime():
    pid = int(subprocess.check_output(
        ["systemctl", "show", "vault-agent.service", "-p", "MainPID", "--value"], timeout=5))
    require(pid > 1)
    verify_config(os.environ["EXPECTED_VAULT_COMMAND"], Path(f"/proc/{pid}/cmdline").read_bytes())
    mounts = json.loads(docker("inspect", "--format", "{{json .Mounts}}", "hermes-agent"))
    for category in ("meta", "research", "development"):
        require(any(m["Destination"] == "/opt/skills-" + category and not m["RW"]
                    and m["Source"] == os.environ["SKILL_ROOT"] + "/" + category for m in mounts))
    docker("exec", "--user", "10000", "hermes-agent", "test", "-r",
           "/opt/skills-development/homelab-repo-ops/SKILL.md")


def check(mode, keys):
    authorize(keys[0])
    if mode == "ready":
        return
    try:
        matches = all(hmac.compare_digest(a, b) for a, b in zip(keys, running_keys(), strict=True))
    except ValueError:
        matches = False
    if mode == "reconcile":
        if not matches:
            restart()
        return
    require(mode == "health" and matches)
    verify_runtime()
    # The API can accept HTTP before both transports finish connecting.
    deadline = time.monotonic() + 18
    for attempt in range(7):
        try:
            check_gateway()
            return
        except (ValueError, KeyError, subprocess.CalledProcessError):
            if attempt == 6 or time.monotonic() >= deadline:
                raise
            time.sleep(3)


def check_gateway():
    status = docker("exec", "hermes-agent", "/opt/hermes/.venv/bin/python", "-B", "-c", """
import json,time
from ruamel.yaml import YAML
state=json.load(open('/opt/data/gateway_state.json'))
heartbeat=json.load(open('/opt/data/state/gateway.heartbeat'))
model=YAML(typ='safe').load(open('/opt/data/config.yaml'))['model']['default']
print(json.dumps([state,time.monotonic()-heartbeat['monotonic'],model]))
""")
    gateway(*json.loads(status))


def check_skills(root):
    for category in ("meta", "research", "development"):
        directory = root / category
        require(directory.is_dir() and any(p.is_file() and p.stat().st_size
                                           for p in directory.rglob("SKILL.md")))
    guidance = root / "development/homelab-repo-ops/SKILL.md"
    require(guidance.is_file() and guidance.stat().st_size)


def write_mobile_env(path, model_key):
    # A new internal credential lives only for this container generation.
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o400), "w") as out:
        out.write(f"OPENAI_API_KEY={model_key}\nAPI_SERVER_KEY={secrets.token_urlsafe(32)}\n")


def render(token, env, mobile_env):
    upstream = server_key(env.splitlines())
    require(re.fullmatch(r"[A-Za-z0-9_-]{43}", token) and token != upstream)
    mobile_route = "            return 503;"
    if mobile_env is not None:
        mobile = server_key(mobile_env.splitlines())
        require(mobile not in (upstream, token))
        mobile_route = f"""
            proxy_set_header Accept $http_accept;
            proxy_set_header Content-Type $http_content_type;
            proxy_set_header Last-Event-ID $http_last_event_id;
            proxy_set_header X-Hermes-Session-Id $http_x_hermes_session_id;
            proxy_set_header X-Hermes-Session-Key $http_x_hermes_session_key;
            set $agent hermes-conduit:8642;
            proxy_pass http://$agent;
            proxy_set_header Connection "";
            proxy_set_header Authorization "Bearer {mobile}";"""
    session = (r"(api_[0-9]{10}_[0-9a-f]{8}|run_[0-9a-f]{32}|"
               r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})")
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
        ~^GET:/v1/(models|capabilities|toolsets)$ 1;
        ~^GET:/v1/responses/[A-Za-z0-9_-]+$ 1;
        ~^GET:/v1/runs/[A-Za-z0-9_-]+(/events)?$ 1;
        ~^POST:/v1/(responses|runs)$ 1;
        ~^POST:/api/platforms/conduit/events$ 1;
        ~^GET:/api/jobs[?]include_disabled=true$ 1;
        ~^POST:/api/jobs$ 1;
        ~^GET:/api/sessions([?]limit=200)?$ 1;
        ~^POST:/api/sessions$ 1;
        "~^GET:/api/sessions/{session}(/messages)?$" 1;
        "~^(PATCH|DELETE):/api/jobs/[0-9a-f]{{12}}$" 1;
        "~^POST:/api/jobs/[0-9a-f]{{12}}/(pause|resume|run)$" 1;
        ~^POST:/v1/runs/[A-Za-z0-9_-]+/stop$ 1;
    }}
    server {{
        listen unix:/run/mobile/chat.sock;
        client_max_body_size 16m;
        if ($http_authorization != "Bearer {token}") {{ return 401; }}
        if ($chat = 0) {{ return 404; }}
        proxy_pass_request_headers off;
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_read_timeout 10m;
        location /api/jobs {{
            set $primary hermes-agent:8642;
            proxy_pass http://$primary;
            proxy_set_header Content-Type $http_content_type;
            proxy_set_header Authorization "Bearer {upstream}";
        }}
        location / {{
{mobile_route}
        }}
    }}
}}
"""


def live_env(container):
    # A pending render may not have passed the agent's authorization gate yet.
    raw = subprocess.check_output(
        ["docker", "inspect", "--format", "{{if .State.Running}}{{json .Config.Env}}{{end}}",
         container], timeout=8, stderr=subprocess.DEVNULL)
    return "\n".join(line for line in json.loads(raw) if line.lstrip().startswith("API_SERVER_KEY="))


def mobile_env():
    try:
        mobile = live_env("hermes-conduit")
        server_key(mobile.splitlines())
        return mobile
    except (subprocess.SubprocessError, ValueError, OSError):
        # Keep jobs available without ever falling back to primary chat.
        return None


def live_config(token):
    return render(token, live_env("hermes-agent"), mobile_env())


def prepare_socket(directory):
    # Runs as the SWAG uid after the previous container stops. A killed
    # Nginx can leave a socket inode on the persistent mount.
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o700)
    node = directory / "chat.sock"
    try:
        existing = node.lstat()
    except FileNotFoundError:
        return
    require(stat.S_ISSOCK(existing.st_mode) and existing.st_uid == os.geteuid())
    with socket.socket(socket.AF_UNIX) as probe:
        probe.settimeout(1)
        require(probe.connect_ex(str(node)) == errno.ECONNREFUSED)
    require(os.path.samestat(existing, node.lstat()))
    node.unlink()


PHONE = Path("/run/vault-agent/romozinha-conduit.token")
PROXY = Path("/run/romozinha-conduit/nginx.conf")


def phone_matches(device, active):
    # The read-only bind is regenerated only in ExecStartPre, before Nginx
    # starts. Compare it independently of Hermes and LiteLLM availability.
    try:
        token = device.read_text()
        current = active.read_text()
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token) or (
                f'if ($http_authorization != "Bearer {token}")' not in current):
            return False
        # Retry a failed inspection without cycling the jobs route every minute.
        return "return 503;" not in current or mobile_env() is None
    except (OSError, UnicodeError):
        return False


def configure_proxy():
    config = live_config(PHONE.read_text())
    # The non-root container receives just this file via a read-only bind mount.
    PROXY.write_text(config)
    PROXY.chmod(0o444)


if __name__ == "__main__":
    try:
        if sys.argv[1] == "phone-current":
            # ExecCondition skips the refresh only on a verified match.
            sys.exit(1 if phone_matches(PHONE, PROXY) else 0)
        elif sys.argv[1] == "prepare-socket":
            prepare_socket(Path(sys.argv[2]))
        elif sys.argv[1] == "mobile-env":
            check_skills(Path(os.environ["SKILL_ROOT"]))
            key, _ = rendered_keys()
            authorize(key)
            write_mobile_env(Path("/run/hermes-conduit/api.env"), key)
        elif sys.argv[1] == "conduit":
            configure_proxy()
        else:
            check(sys.argv[1], rendered_keys())
    except Exception:
        sys.exit("Romozina check failed: " + sys.argv[1])
